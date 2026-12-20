"""Application-level regressions against the real maintained starter producers."""
from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import compact_budget as budget, dev_tool_distribution as distribution
from tools.dev_workflow import (compact_cli, compact_edit, compact_model as model, compact_project as project,
                                compact_session as session, compact_store, compact_tests, paths, shared_sources, project as legacy)
from tools.dev_workflow.common import DevError, HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, encode

COMMIT = 'b' * 40


def toolkit(base: Path, language='c', *, abi=HOST_ABI):
    """Only compiler inventory bytes are synthetic. No compiler runs here."""
    slot = base / language
    for name in ('sdk/bin/python', 'recipe/tools/dev_guest_recipe.py', 'sdk/bin/capsule-contracts',
                 'sdk/bin/capsule-test-signer', 'sdk/bin/wasm-tools', 'sdk/bin/wit-bindgen',
                 'sdk/rust/bin/cargo', 'sdk/rust/bin/rustc'):
        file = slot / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(name.encode())
    distribution.compiler_inventory(slot, COMMIT, language, host_abi=abi)
    index = distribution.templates(slot, COMMIT, language, host_abi=abi)
    entries = []
    for path in sorted(slot.rglob('*')):
        if path.is_file():
            raw = path.read_bytes()
            entries.append({'path': path.relative_to(slot).as_posix(), 'sha256': digest(raw),
                            'size': len(raw), 'executable': False})
    return slot, {'files': entries, 'sourceCommit': COMMIT, 'hostAbi': abi,
                  'version': '0.1.0-beta.1', 'archive': {'sha256': digest(encode(entries))}}, set(index)


def selected(slot, inventory, spec):
    return project.Template.load(slot, inventory, spec, release='a' * 40,
                                 selection=digest(b'selection'), runtime=digest(b'runtime'))


class Projects(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute()
        self.store = self.root / 'home'
        paths.new_directory(self.store)

    def test_interrupted_projection_reclaims_only_owned_partial_files_including_provider(self):
        import sys
        from types import SimpleNamespace
        from tools.dev_workflow import compact_scratch as scratch
        program = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from tools.dev_workflow import compact_scratch, paths
view = SimpleNamespace(files={'src/code.c': b''}, libraries=None)
with compact_scratch.private(Path(sys.argv[2]), view) as p:
    paths.new_directory(p)
    paths.new_directory(p / 'src')
    paths.write_new(p / 'src/code.c', b'part')
    paths.new_directory(p / 'provider')
    compact_scratch.reserve_handoff(p, {'application/component.wasm': {}})
    paths.new_directory(p / 'provider/handoff/application')
    paths.write_new(p / 'provider/handoff/application/component.wasm', b'part')
    os._exit(79)
"""
        other = self.store / 'prepare-other'
        paths.new_directory(other)
        paths.write_new(other / 'keep', b'mine')
        result = subprocess.run([sys.executable, '-I', '-B', '-c', program,
                                 str(Path(__file__).resolve().parents[2]), str(self.store)], check=False)
        self.assertEqual(result.returncode, 79)
        abandoned, = self.store.glob('prepare-0-*/project')
        self.assertEqual((abandoned / 'src/code.c').read_bytes(), b'part')
        view = SimpleNamespace(files={}, libraries=None)
        with scratch.private(self.store, view) as fresh:
            self.assertFalse(abandoned.parent.exists())
            self.assertNotEqual(abandoned, fresh)
            with scratch.private(self.store, view) as second:
                self.assertNotEqual(fresh.parent, second.parent)
                self.assertTrue(fresh.parent.is_dir())
            self.assertFalse(second.parent.exists())
        self.assertEqual((other / 'keep').read_bytes(), b'mine')
        self.assertEqual(list(self.store.glob('preparation-*.json')), [])

    def test_private_projection_does_not_remove_unknown_or_linked_files(self):
        from types import SimpleNamespace
        from tools.dev_workflow import compact_scratch as scratch
        view = SimpleNamespace(files={'entry.c': b'code'}, libraries=None)
        outside = self.root / 'entry.c'
        outside.write_bytes(b'owner')
        with self.assertRaises((DevError, OSError)):
            with scratch.private(self.store, view) as directory:
                paths.new_directory(directory)
                paths.write_new(directory / 'extra', b'keep')
                (directory / 'entry.c').hardlink_to(outside)
        self.assertEqual(outside.read_bytes(), b'owner')
        self.assertTrue((directory / 'entry.c').is_file())
        (directory / 'entry.c').unlink()
        with self.assertRaises((DevError, OSError)):
            with scratch.private(self.store, view):
                self.fail('unexpected file must block recovery')
        self.assertEqual((directory / 'extra').read_bytes(), b'keep')
        (directory / 'extra').unlink()
        with scratch.private(self.store, view):
            self.assertFalse(directory.parent.exists())

    def test_checkout_identity_preserves_a_reopen_and_distinguishes_a_replaced_repository(self):
        checkout = self.root / 'shop'
        metadata = checkout / '.git'
        metadata.mkdir(parents=True)
        (metadata / 'config').write_bytes(b'[core]\n\tbare = false\n')
        selected = compact_store.location(checkout)
        self.assertEqual(selected, compact_store.location(checkout))
        metadata.rename(self.root / 'prior-repository')
        metadata.mkdir()
        (metadata / 'config').write_bytes(b'[core]\n\tbare = false\n')
        self.assertNotEqual(selected, compact_store.location(checkout))
        second = compact_store.location(checkout)
        (metadata / 'config').write_bytes(b'[core]\n\tbare = true\n')
        self.assertNotEqual(second, compact_store.location(checkout))

    def test_all_starters_include_cases_and_meet_each_individual_budget(self):
        visited = set()
        for abi in (HOST_ABI, TRANSACTION_HOST_ABI):
            for language in budget.BASELINE:
                with self.subTest(language=language, abi=abi):
                    slot, inventory, templates = toolkit(self.root / abi, language, abi=abi)
                    pool = slot / 'templates' / language / '_sdk'
                    self.assertGreater(len(list(pool.iterdir())), 0)
                    for name in sorted(templates):
                        with self.subTest(template=name):
                            spec = model.Spec('post-office', language, name)
                            kit = selected(slot, inventory, spec)
                            files = kit.scaffold(spec)
                            view = project.expand(spec, kit, files)
                            original = decode(kit.files[compact_tests.SCENARIOS])['scenarios']
                            self.assertEqual(len(view.cases), len(original))
                            for left, right in zip(original, view.cases):
                                self.assertEqual(right['service'], 'examples/post-office')
                                for key in ('id', 'expect', 'required', 'timeoutMillis', 'function', 'execution'):
                                    self.assertEqual(left.get(key), right.get(key))
                                self.assertEqual(decode(kit.files[left['input']]), decode(view.files[right['input']]))
                                if 'payload' in left['expect']:
                                    path = left['expect']['payload']
                                    self.assertEqual(kit.files[path], view.files[path])
                            directory = self.root / ('client ' + language + ' ' + name)
                            project.create(directory, files)
                            subprocess.run(['git', 'init', '-q', directory], check=True)
                            report = budget.checkout(directory, node_cases=len(view.cases))
                            self.assertEqual(report['bytes'], sum(map(len, files.values())))
                            self.assertEqual(report['files'], len(files))
                            visited.add((language, name))
        self.assertEqual(visited, {(lang, name) for lang, rows in budget.BASELINE.items()
                                   for name in budget.ORDER[:len(rows)]})

    def test_model_boundaries_and_comments(self):
        valid = b'language="rust"\nname = "hello" # human comment\n'
        self.assertEqual(model.Spec.load(valid), model.Spec('hello', 'rust'))
        for invalid in [b'language="java"', b'format=2', b'format=true', b'path="/tmp"', b'command="build"',
                        b'source="../escape"', b'source="Target"', b'source="src/COM1.h"', b'\xff', b'api="src/app.wit"',
                        b'[limits]\nchildCalls=-1', b'[limits]\nunknown=1', b'[limits]\nchildCalls=1.5']:
            with self.subTest(invalid=invalid), self.assertRaises(DevError):
                model.Spec.load(valid + invalid)
        for word in ('A', 'a.', 'a--b', 'test/path', 'COM2', 'nul', 'nu\u0308l', 'a' * 49):
            with self.assertRaises(DevError):
                model.label(word)
        (self.root / model.MANIFEST).write_bytes(valid)
        root = self.root / 'checkout'
        (root / '.git').mkdir(parents=True)
        with self.assertRaisesRegex(DevError, 'no lsf.toml'):
            model.discover(root)
        (root / model.MANIFEST).write_bytes(valid)
        (root / model.LEGACY[0]).touch()
        with self.assertRaisesRegex(DevError, 'conflicting'):
            model.discover(root)

    def test_signed_membership_and_missing_or_modified_sdk_objects(self):
        spec = model.Spec('hello', 'c')
        slot, inventory, _ = toolkit(self.root)
        kit = selected(slot, inventory, spec)
        reference = {'bundle': kit.pins.bundle, 'preset': kit.pins.preset, 'manifest': kit.pins.manifest,
                     'template': 'greeting'}
        view = project.expand(spec, kit, kit.scaffold(spec))
        data = {n: b for n, b in view.files.items() if not legacy.shared_source(n)}
        record = project.snapshot_of(view.files)
        with patch.object(shared_sources.tool_install, 'inspect', return_value=(
                    {'bundle': kit.pins.bundle[7:], 'language': spec.language}, kit.pins.manifest)), \
             patch.object(shared_sources.tool_install, 'selected_root', return_value=str(slot)), \
             patch.object(shared_sources.bundle, 'cached', return_value=inventory):
            with self.assertRaises(DevError):
                shared_sources.restore(self.root, {**reference, 'template': 'shipping'}, view.descriptor, record, data)
            self.assertGreater(shared_sources.restore(self.root, reference, view.descriptor, record, data), 0)
            self.assertEqual(data, view.files)
            imported = model.Spec.load(spec.render() + b'[access]\nsecrets = ["dev-reading"]\n')
            extra = project.expand(imported, kit, kit.scaffold(imported))
            omitted = {n: b for n, b in extra.files.items() if not legacy.shared_source(n)}
            shared_sources.restore(self.root, reference, extra.descriptor, project.snapshot_of(extra.files), omitted)
            self.assertEqual(omitted, extra.files)
            tampered = {**extra.files, 'app/wit/deps/secrets/package.wit': b'other'}
            with self.assertRaisesRegex(DevError, 'membership'):
                shared_sources.restore(self.root, reference, extra.descriptor, project.snapshot_of(tampered),
                                       {n: b for n, b in extra.files.items() if not legacy.shared_source(n)})
            with self.assertRaisesRegex(DevError, 'overlap'):
                shared_sources.restore(self.root, reference, view.descriptor, record, data)
        first = next((slot / 'templates/c/_sdk').iterdir())
        first.write_bytes(b'other SDK')
        with self.assertRaises(DevError):
            selected(slot, inventory, spec)

    def test_budgets_account_for_hidden_files_missing_cases_and_blobs(self):
        slot, inventory, _ = toolkit(self.root)
        spec = model.Spec('hello', 'c')
        good = selected(slot, inventory, spec).scaffold(spec)
        for name, content in [('src/app.c', b'PK\x03\x04'), ('src/hidden', b'x' * 65537),
                              ('src/pointer', b'version https://git-lfs.github.com/spec/v1'),
                              ('vendor/trick.c', b'normal'), ('tests/cases.toml', b'case=[]'),
                              ('src/hidden', b'xx' * 3100)]:
            with self.assertRaises(DevError):
                budget.measure({**good, name: content})
        directory = self.root / 'app'
        project.create(directory, good)
        subprocess.run(['git', 'init', '-q', directory], check=True)
        (directory / '.gitignore').write_text('hidden\n')
        (directory / 'hidden').write_text('hello')
        with self.assertRaisesRegex(DevError, 'hidden'):
            budget.checkout(directory)

    def test_approval_scope_stale_request_and_source_only_changes(self):
        slot, inventory, _ = toolkit(self.root)
        spec = model.Spec('hello', 'c')
        kit = selected(slot, inventory, spec)
        files = kit.scaffold(spec)
        before = project.expand(spec, kit, files)
        directory = self.root / 'app'
        project.create(directory, files)
        with self.assertRaises(DevError):
            project.create(directory, files)
        files['src/main.c'] += b'\n'
        after = project.expand(spec, kit, files)
        self.assertNotEqual(before.identity, after.identity)
        self.assertEqual(before.recipe, after.recipe)
        self.assertEqual(before.pins, after.pins)
        request = compact_store.Decision('build', 'build', {'recipe': before.recipe})
        place = compact_store.project_home(self.store, directory, create=True)
        with self.assertRaises(DevError):
            request.confirm(place, ask=lambda _: True, check=lambda: (_ for _ in ()).throw(DevError('stale')))
        self.assertFalse(request.granted(place))
        request.confirm(place, ask=lambda _: True, check=lambda: None)
        self.assertTrue(request.granted(place))
        directory.rename(self.root / 'moved')
        self.assertFalse(request.granted(compact_store.project_home(self.store, self.root / 'moved')))

    def test_new_and_adopt_honor_parent_and_nested_ignores_without_running_git(self):
        slot, inventory, _ = toolkit(self.root)
        spec = model.Spec('service', 'c')
        kit = selected(slot, inventory, spec)
        names = kit.scaffold(spec)
        repo = self.root / 'monorepo'
        (repo / '.git/info').mkdir(parents=True)
        ignore = repo / '.gitignore'
        local = repo / '.git/info/exclude'
        app = repo / 'apps/service'
        app.parent.mkdir()
        ignore.write_text('/apps/**/lsf.lock\n')
        with self.assertRaisesRegex(DevError, 'gitignore:1 hides apps/service/lsf.lock'):
            project.create(app, names)
        self.assertFalse(app.exists())
        ignore.write_text('**/*.lock\n!apps/service/lsf.lock\n')
        local.write_text('apps/service/src/\n')
        app.mkdir()
        with self.assertRaisesRegex(DevError, 'exclude:1 hides apps/service/src'):
            compact_edit.adoption(self.store, app, kit, spec, commit=False)
        self.assertFalse(list(app.iterdir()))
        local.write_text('')
        (app / 'tests').mkdir()
        (app / 'tests/.gitignore').write_text('cases.*\n')
        with self.assertRaisesRegex(DevError, 'tests/.gitignore:1 hides'):
            compact_edit.adoption(self.store, app, kit, spec, commit=True)
        self.assertFalse((app / model.MANIFEST).exists())
        (app / 'tests/.gitignore').write_text('/other.toml\n')
        self.assertTrue(compact_edit.adoption(self.store, app, kit, spec, commit=False)['preview'])

    def test_two_creators_publish_once_and_reject_a_competing_root(self):
        from concurrent.futures import ThreadPoolExecutor
        directory = self.root / 'new project'
        values = {model.MANIFEST: b'name="hello"\nlanguage="c"\n', 'src/main.c': b'hello\n'}
        def create(number):
            try:
                project.create(directory, {**values, 'src/test.c': bytes([number])})
                return number
            except (DevError, FileExistsError):
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(create, [1, 2]))
        winner, = [v for v in outcomes if v is not None]
        self.assertEqual((directory / 'src/test.c').read_bytes(), bytes([winner]))
        self.assertFalse(list(self.root.glob('.lsf-new-*')))
        with self.assertRaisesRegex(DevError, 'another application'):
            project.create(directory / 'sibling', values)
        (directory / 'src/lsf.toml').write_bytes(values[model.MANIFEST])
        with self.assertRaisesRegex(DevError, 'another application'):
            model.discover(directory / 'src')

    def test_adopt_without_replacing_user_files_and_scope_cli_requests(self):
        slot, inventory, _ = toolkit(self.root)
        spec = model.Spec('hello', 'c')
        kit = selected(slot, inventory, spec)
        app = self.root / 'files with spaces'
        app.mkdir()
        (app / 'README.md').write_bytes(b'uncommitted')
        preview = compact_edit.adoption(self.store, app, kit, spec, commit=False)
        self.assertTrue(preview['preview'])
        self.assertEqual([p.name for p in app.iterdir()], ['README.md'])
        compact_edit.adoption(self.store, app, kit, spec, commit=True)
        self.assertEqual((app / 'README.md').read_bytes(), b'uncommitted')
        record, files = project.observe(app, spec, kit.pins)
        view = project.expand(spec, kit, files)
        self.assertEqual(record['identity'], view.authored)
        self.assertEqual(session.arguments(view, values=['Mira'])['service'], 'examples/hello')
        with self.assertRaises(DevError):
            session.arguments(view, 'unknown', ['name'])
        with self.assertRaises(DevError):
            compact_cli.Terminal(compact_cli.parser().parse_args(['--approve', 'build=sha256:abcd', 'run']))
        self.assertFalse(compact_cli.Terminal(compact_cli.parser().parse_args(['--json', 'run'])).interactive)
