"""Exercise the real project adapters and protected records across two fixture releases."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow import (compact_cli as cli, compact_model as model, compact_project as project,
                                compact_session as session, compact_store as store,
                                paths, state, toolkit_versions as versions)
from tools.dev_workflow.common import DevError, digest, encode
from tools.tests import test_compact_projects as starters


def installation(base, number, language='c'):
    commit = str(number) * 40
    root = base / ('lsf-' + commit[:16])
    if not root.exists():
        paths.new_directory(root)
        paths.new_directory(root / 'bundles')
    with patch.object(starters, 'COMMIT', commit):
        slot, inventory, _ = starters.toolkit(root, language)
    inventory.update(schemaVersion='latent.dev.bundle.v1', protocol='latent.dev.protocol.v1', target='linux-x86_64',
                     version='0.1.0-beta.' + str(number), licenses=['LICENSE.txt'], sbom='sbom.spdx.json')
    for name in ('LICENSE.txt', 'sbom.spdx.json'):
        raw = name.encode() + commit.encode()
        paths.write_new(slot / name, raw)
        inventory['files'].append(dict(path=name, size=len(raw), sha256=digest(raw), executable=False))
    inventory['archive'].update(name='sdk.zip', size=1)
    slot.chmod(0o700)
    state.atomic(slot, 'verified-bundle.json', inventory)
    spec = model.Spec('upgrade', language, 'greeting')
    pins = starters.selected(slot, inventory, spec).pins
    slot.rename(root / 'bundles' / pins.bundle[7:])
    record = dict(language=language, source=commit, profile='standard', version=pins.version, backend='linux',
                  bundle=pins.bundle, manifest=pins.manifest, templates={'greeting': pins.preset},
                  helper=digest(commit.encode()), receipt=digest(commit.encode()),
                  origin=dict(release=pins.release, runtime=pins.runtime, selection=pins.selection))
    state.atomic(root, store.selection_name(pins), record)
    state.atomic(root, store.catalog_name(spec), {'selection': store.selection_name(pins)})
    return root


class Update(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = tempfile.TemporaryDirectory()
        cls.addClassCleanup(owner.cleanup)
        cls.root = Path(owner.name).resolve()
        cls.old = installation(cls.root, 1)
        cls.new = installation(cls.root, 2)
        for version in (1, 2):
            installation(cls.root, version, 'typescript')

    def setUp(self):
        scope = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(scope.cleanup)
        self.parent = Path(scope.name)
        self.app = self.parent / 'service'
        self.call(self.old, 'new', 'service', '--lang', 'c', directory=self.parent)
        self.lock = self.app / model.LOCK
        self.original = self.lock.read_bytes()

    def call(self, root, *argv, directory=None, accept=True):
        args = cli.parser().parse_args(cli.normalize([*argv, '--json', '--project', str(directory or self.app),
                                                      '--state-root', str(root)]))
        terminal = cli.Terminal(args)
        terminal.ask = lambda request: accept
        return cli.dispatch(args, terminal)

    def test_isolated_trial_keeps_previous_checkout_until_success_then_exact_rollback(self):
        preview = self.call(self.new, 'update', '--stage')
        changes = preview['toolkitChanges'][0]['changes']
        self.assertIn('helper', changes)
        self.assertIn('licenses', changes)
        self.assertEqual(self.original, self.lock.read_bytes())
        with self.assertRaisesRegex(DevError, 'approval-required'):
            self.call(self.new, 'update', '--apply', accept=False)
        def run(owner, command, **options):
            self.assertEqual('test', command)
            self.assertTrue(owner.home.name.startswith('trial-'))
            self.assertNotEqual(owner.view.pins, project.manifest(self.app)[1])
            owner.check_inputs()
            return {'passed': True}
        with patch.object(session.Session, 'run', run):
            self.assertTrue(self.call(self.new, 'update', '--apply')['changed'])
            self.assertNotEqual(self.original, self.lock.read_bytes())
            with self.assertRaisesRegex(DevError, 'downgrade'):
                self.call(self.old, 'update', '--apply')
            self.assertTrue(self.call(self.new, 'rollback', '--apply')['changed'])
        self.assertEqual(self.original, self.lock.read_bytes())

    def test_failed_checks_and_concurrent_source_change_are_non_destructive(self):
        with patch.object(session.Session, 'run', return_value={'passed': False}):
            with self.assertRaisesRegex(DevError, 'candidate checks failed'):
                self.call(self.new, 'update', '--apply')
        def change(*args, **kwargs):
            with (self.app / 'src/main.c').open('ab') as source:
                source.write(b'\n')
            return {'passed': True}
        with patch.object(session.Session, 'run', change):
            with self.assertRaisesRegex(DevError, 'source changed'):
                self.call(self.new, 'update', '--apply')
        self.assertEqual(self.original, self.lock.read_bytes())

    def test_workspace_and_web_preview(self):
        self.call(self.old, 'workspace', 'new', 'pair', '--provider', 'c', directory=self.parent)
        result = self.call(self.new, 'update', directory=self.parent / 'pair')
        self.assertEqual(['prices', 'checkout'], [m['member'] for m in result['toolkitChanges']])
        self.call(self.old, 'web', 'new', 'store', '--api', directory=self.parent)
        self.assertEqual('review', self.call(self.new, 'update', directory=self.parent / 'store')['stage'])

    def test_protect_retained_state_and_blocked_tools(self):
        home = store.project_home(self.old, self.app, create=True)
        state.atomic(home, session.SESSION, {'active': {'persistent': True}})
        with self.assertRaisesRegex(DevError, 'retained state'):
            self.call(self.new, 'update', '--apply')
        try:
            state.atomic(self.old, 'blocked-' + '1' * 40 + '.json', {'sourceCommit': '1' * 40})
            with self.assertRaisesRegex(DevError, 'blocked locally'):
                self.call(self.new, 'update')
        finally:
            (self.old / ('blocked-' + '1' * 40 + '.json')).unlink()
        self.assertEqual(self.original, self.lock.read_bytes())

    def test_old_lock_needs_installed_exact_official_selection(self):
        meta = {'mode': 'release', 'version': '0.1.0-beta.2'}
        lock = vars(project.manifest(self.app)[1])
        fields = dict(backend='linux', language='c', profile='standard')
        with self.assertRaisesRegex(DevError, 'original launcher'):
            versions.installed(self.new, meta, lock, **fields)
        item = dict(**fields, sourceCommit=lock['source'], channel='release', version=lock['version'])
        state.atomic(self.old, versions.key(item), {'selection': item})
        self.assertEqual((self.old, item), versions.installed(self.new, meta, lock, **fields))
        with self.assertRaisesRegex(DevError, 'invalid toolkit source'):
            versions.folder(self.new, '../')
