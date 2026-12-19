"""Only re-creatable toolkit objects are eligible for removal."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import lsf_cache, lsf_inventory
from tools.dev_workflow import bundle, paths, state, toolkit_versions as versions
from tools.dev_workflow.common import DevError, HOST_ABI, digest, encode


class SlotInspection(unittest.TestCase):
    def test_counts_only_local_reservations_without_changing_user_state(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve() / 'account'
            self.assertIsNone(lsf_inventory.local_slots(root))
            self.assertFalse(root.exists())
            paths.new_directory(root)
            active = state.new_workspace(root, 'test-live')
            base = root / 'revisions'
            paths.new_directory(base)
            refused = state.new_workspace(base, 'test-refused')
            state.atomic(refused, state.CANDIDATE_SETUP, {'claim': digest(b'claim'), 'stage': 'conflict'})
            waiting = state.new_workspace(base, 'test-pending')
            state.atomic(waiting, state.CANDIDATE_SETUP, {'claim': digest(b'unknown'), 'stage': 'pending'})
            files = {f: f.read_bytes() for f in root.rglob('*') if f.is_file()}
            with patch.object(state, 'MAX_WORKSPACES', 1):
                usage = lsf_inventory.local_slots(root)
            self.assertEqual((usage['hosts'], usage['revisions'], usage['limitPerRegistry']), (1, 1, 1))
            self.assertIn('lsf clean', usage['next'])
            self.assertNotIn(str(active), str(usage))
            self.assertEqual(files, {f: f.read_bytes() for f in root.rglob('*') if f.is_file()})
            state.atomic(active, 'purged.json', {'state': 'purged', 'workspace': active.name})
            self.assertEqual(lsf_inventory.local_slots(root)['hosts'], 0)
            self.assertNotIn('next', lsf_inventory.local_slots(root))


class Recovery(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        installation = self.root / ('distribution-' + 'a' * 64)
        self.source = installation / 'inputs/c'
        for path in (installation, installation / 'inputs', self.source):
            paths.new_directory(path)
        sdk = self.source / 'sdk.zip'
        data = {'licenses/terms.txt': b'terms', 'sbom.json': b'{}', 'bin/tool': b'compiler'}
        with zipfile.ZipFile(sdk, 'w') as archive:
            for path, raw in data.items():
                archive.writestr(path, raw)
        key = self.key = digest(sdk.read_bytes())
        metadata = dict(schemaVersion='latent.dev.bundle.v1', protocol='latent.dev.protocol.v1',
            hostAbi=HOST_ABI, target='linux-x86_64', sourceCommit='c' * 40, version='0.1.0-beta.1',
            licenses=['licenses/terms.txt'], sbom='sbom.json', archive=dict(name='sdk.zip',
                size=sdk.stat().st_size, sha256=key), files=[
                dict(path=p, sha256=digest(b), size=len(b), executable=p.startswith('bin/')) for p, b in data.items()])
        state.atomic(self.source, 'developer-bundle.json', metadata)
        self.slot = bundle.cache(self.root, self.source, metadata)
        state.atomic(installation, 'verified.json', dict(selectionSha256=digest(b'selection'), bundles={'c': key}))
        self.record = dict(bundle=key, manifest=digest(encode(metadata)), directory=str(installation / 'inputs'),
                           language='c', profile='standard', source=metadata['sourceCommit'], version=metadata['version'],
                           backend='linux', receipt=digest(b'selection'))
        self.kit = 'kit-' + 'a' * 64 + '.json'
        state.atomic(self.root, self.kit, self.record)

    def cli(self, *args):
        result = {}
        lsf_inventory.cache(list(args), self.root, lambda mode, **kwargs: result.update(kwargs))
        return result

    def test_default_and_offline_pins_readers_and_project_dependencies(self):
        self.assertIn(self.key, self.cli('prune')['reclaim'])
        state.atomic(self.root, 'current-c-standard.json', {'selection': self.kit})
        self.assertNotIn(self.key, self.cli('prune')['reclaim'])
        self.cli('pin', '--bundle', self.key, '--apply')
        with self.assertRaisesRegex(DevError, 'keep this bundle'):
            self.cli('prune', '--bundle', self.key, '--apply')
        self.cli('unpin', '--bundle', self.key, '--apply')
        with versions.reader(self.root):
            with self.assertRaises((DevError, OSError)):
                self.cli('prune', '--bundle', self.key, '--apply')
        project = self.root / ('app-' + '9' * 64)
        paths.new_directory(project)
        state.atomic(project, 'pin.json', self.record)
        self.assertFalse(lsf_inventory.scan(self.root, explicit=self.key)['reclaim'])
        self.assertTrue(self.slot.exists())

    def test_partial_removal_resumes_from_detached_exact_inventory(self):
        original = lsf_cache.os.unlink
        failed = []
        def interrupt(path, *args, **kwargs):
            if 'pruning-' in str(path) and str(path).endswith('sbom.json') and not failed:
                failed.append(True)
                raise InterruptedError()
            return original(path, *args, **kwargs)
        with patch.object(lsf_cache.os, 'unlink', interrupt):
            with self.assertRaises(InterruptedError):
                self.cli('prune', '--apply')
        self.assertEqual(self.cli('list')['unfinishedRemovals'], [self.key])
        self.cli('prune', '--apply')
        self.assertFalse(self.slot.exists())
        self.assertTrue((self.source / 'sdk.zip').exists())
        self.assertFalse(self.cli('list')['unfinishedRemovals'])

    def test_tampering_and_author_files_are_preserved_by_repair(self):
        (self.slot / 'bin/tool').write_bytes(b'damaged')
        (self.slot / 'personal').write_bytes(b'unknown')
        self.assertFalse(self.cli('prune', '--apply')['reclaim'])
        retained = self.cli('repair', '--bundle', self.key, '--apply')['retained']
        self.assertEqual((self.root / retained / 'personal').read_bytes(), b'unknown')
        self.assertEqual((self.slot / 'bin/tool').read_bytes(), b'compiler')
        (self.source / 'sdk.zip').write_bytes(b'broken')
        self.assertFalse(self.cli('prune', '--apply')['reclaim'])
        with self.assertRaises(DevError):
            self.cli('repair', '--bundle', self.key, '--apply')
        self.assertTrue(self.slot.exists())

    def test_read_only_probe_and_conservative_local_block(self):
        with patch('tools.lsf_host.subprocess.run', side_effect=AssertionError):
            report = lsf_inventory.host(self.root, 'ssh')
        self.assertIn('remote', report)
        self.assertFalse(report['readyForPreparation'])
        command = ['--source', self.record['source'], '--apply']
        self.cli('block', *command)
        with self.assertRaisesRegex(DevError, 'blocked locally'):
            versions.check(self.root, self.record['source'])
        self.cli('unblock', *command)
        versions.check(self.root, self.record['source'])
