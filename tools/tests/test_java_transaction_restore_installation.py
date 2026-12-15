"""Real filesystem custody controls, separate from native restore qualification."""
from pathlib import Path
from types import SimpleNamespace
import copy
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.java_transaction_qualification import restore_installation as restore
from tools.java_transaction_qualification.state_configuration import declaration


class RestoreInstallationCustody(unittest.TestCase):
    def client(self):
        return SimpleNamespace(deadline=time.monotonic() + 30,
                               cancellation=SimpleNamespace(check=lambda: None))

    def staged(self, root):
        destination = root / 'destination'
        destination.mkdir(mode=0o700)
        (destination / 'state').mkdir(mode=0o700)
        (destination / 'state/database').write_bytes(b'native restored business state')
        return destination

    def test_copied_catalog_hardlinks_are_independent_and_staged_state_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'source'
            source.mkdir(mode=0o700)
            (source / 'releases').mkdir()
            blob = source / 'releases/blob'
            blob.write_bytes(b'actual signed catalog input')
            os.link(blob, source / 'releases/publication')
            (source / 'state').mkdir()
            (source / 'state/database').write_bytes(b'original business state')
            checkpoint = source / 'checkpoint'
            checkpoint.mkdir()
            (checkpoint / 'clock').write_bytes(b'original protected clock')
            destination = self.staged(root)
            with patch.object(restore, 'require_stopped_owner') as stopped:
                observed = restore.catalogs(self.client(), object(), source, destination, checkpoint)
                stopped.assert_called_once()
            self.assertEqual(observed['files'], 2)
            self.assertEqual(observed['distinctBytes'], len(blob.read_bytes()))
            first, second = destination / 'releases/blob', destination / 'releases/publication'
            self.assertEqual(first.read_bytes(), blob.read_bytes())
            self.assertEqual((first.stat().st_dev, first.stat().st_ino),
                             (second.stat().st_dev, second.stat().st_ino))
            self.assertNotEqual((first.stat().st_dev, first.stat().st_ino),
                                (blob.stat().st_dev, blob.stat().st_ino))
            self.assertEqual(first.stat().st_nlink, 2)
            self.assertEqual((destination / 'state/database').read_bytes(), b'native restored business state')
            self.assertFalse((destination / 'checkpoint').exists())
            self.assertEqual((source / 'state/database').read_bytes(), b'original business state')
            self.assertFalse(observed['currentAuthorityInferred'])

    def test_native_payload_restore_is_preserved_and_newer_source_blobs_are_excluded(self):
        for staged in (True, False):
            with self.subTest(staged=staged), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                source, checkpoint = root / 'source', root / 'checkpoint'
                source.mkdir(mode=0o700)
                checkpoint.mkdir(mode=0o700)
                (source / 'catalog').write_bytes(b'publication')
                original = source / 'provider-blobs-local'
                original.mkdir(mode=0o700)
                (original / 'newer').write_bytes(b'not in the snapshot')
                destination = self.staged(root)
                restored = {'action': 'restore', 'resourcePhysicallyRetired': True, 'pausedForReconciliation': True}
                settings = {'providers': {'blob': {'identity': {'id': 'local'}, 'durableRetention': True}}}
                target = destination / original.name
                if staged:
                    target.mkdir(mode=0o700)
                    (target / 'DURABLE.json').write_bytes(b'restored store identity')
                    restored['destinationPayloadRoot'] = str(target)
                with patch.object(restore, 'require_stopped_owner'):
                    observed = restore.catalogs(self.client(), object(), source, destination, checkpoint,
                                                settings=settings, restored=restored)
                self.assertEqual(observed['files'], 1)
                self.assertEqual((destination / 'catalog').read_bytes(), b'publication')
                self.assertFalse((target / 'newer').exists())
                self.assertEqual(target.exists(), staged)
                if staged:
                    self.assertEqual((target / 'DURABLE.json').read_bytes(), b'restored store identity')

    def test_unrelated_or_unretired_payload_tree_is_refused_before_any_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source, checkpoint = root / 'source', root / 'checkpoint'
            source.mkdir(mode=0o700)
            checkpoint.mkdir(mode=0o700)
            (source / 'catalog').write_bytes(b'publication')
            (source / 'provider-blobs-local').mkdir(mode=0o700)
            destination = self.staged(root)
            payload = destination / 'provider-blobs-local'
            payload.mkdir(mode=0o700)
            settings = {'providers': {'blob': {'identity': {'id': 'local'}, 'durableRetention': True}}}
            receipt = {'action': 'restore', 'destinationPayloadRoot': str(payload),
                       'resourcePhysicallyRetired': True, 'pausedForReconciliation': True}
            for override in ({'destinationPayloadRoot': str(source / payload.name)},
                             {'destinationPayloadRoot': str(payload) + '/.'},
                             {'pausedForReconciliation': False}, {'resourcePhysicallyRetired': False}):
                with self.subTest(override=override), patch.object(restore, 'require_stopped_owner'), self.assertRaises(ValueError):
                    restore.catalogs(self.client(), object(), source, destination, checkpoint,
                                     settings=settings, restored=receipt | override)
            with patch.object(restore, 'require_stopped_owner'), self.assertRaisesRegex(ValueError, 'unexpected-restored'):
                restore.catalogs(self.client(), object(), source, destination, checkpoint, restored=receipt)
            (destination / 'extra').mkdir()
            with patch.object(restore, 'require_stopped_owner'), self.assertRaisesRegex(ValueError, 'fresh-restore'):
                restore.catalogs(self.client(), object(), source, destination, checkpoint,
                                 settings=settings, restored=receipt)
            self.assertFalse((destination / 'catalog').exists())

    def test_external_link_is_refused_before_copying_catalogs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'source'
            source.mkdir(mode=0o700)
            (source / 'catalog').write_bytes(b'linked outside source custody')
            os.link(source / 'catalog', root / 'outside')
            checkpoint = root / 'clock'
            checkpoint.mkdir()
            destination = self.staged(root)
            with patch.object(restore, 'require_stopped_owner'), self.assertRaisesRegex(ValueError, 'links-must-remain'):
                restore.catalogs(self.client(), object(), source, destination, checkpoint)
            self.assertEqual(list(destination.iterdir()), [destination / 'state'])

    def test_source_change_during_copy_refuses_and_retains_failed_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'source'
            source.mkdir(mode=0o700)
            original = source / 'catalog'
            original.write_bytes(b'before')
            checkpoint = root / 'clock'
            checkpoint.mkdir()
            destination = self.staged(root)
            real_sync = os.fsync
            def change(descriptor):
                real_sync(descriptor)
                original.write_bytes(b'changed original')
            with patch.object(restore, 'require_stopped_owner'), patch.object(restore.os, 'fsync', change):
                with self.assertRaisesRegex(ValueError, 'custody-changed'):
                    restore.catalogs(self.client(), object(), source, destination, checkpoint)
            self.assertEqual((destination / 'catalog').read_bytes(), b'before')
            self.assertEqual(original.read_bytes(), b'changed original')

    def test_v2_selection_changes_only_roots_and_creation_and_refuses_overlap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            data = root / 'data'
            data.mkdir()
            (data / 'state').mkdir()
            checkpoint = root / 'checkpoint'
            checkpoint.mkdir()
            original = {'dataDirectory': '/original/data', 'credentials': [{'subject': 'original'}],
                        'providers': {'original': 'unchanged'}, 'state': declaration(root / 'original-clock')}
            before = copy.deepcopy(original)
            selected = restore.selection(original, data, checkpoint)
            self.assertEqual(original, before)
            self.assertEqual(selected['dataDirectory'], str(data))
            expected = dict(original['state'], checkpointRoot=str(checkpoint), createIfMissing=False)
            self.assertEqual(selected['state'], expected)
            self.assertEqual(selected['providers'], original['providers'])
            self.assertEqual(selected['credentials'], original['credentials'])
            self.assertNotIn('stateRoot', selected['state'])
            for invalid in (data / 'state', data):
                with self.assertRaisesRegex(ValueError, 'independently-protected'):
                    restore.selection(original, data, invalid)
            with self.assertRaisesRegex(ValueError, 'explicit-current-v2'):
                restore.selection(dict(original, state={'formatVersion': 1}), data, checkpoint)

    def test_new_nested_catalog_member_refuses_even_when_original_files_and_root_are_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'source'
            source.mkdir(mode=0o700)
            catalog = source / 'catalog'
            catalog.mkdir()
            original = catalog / 'original'
            original.write_bytes(b'original retained record')
            checkpoint = root / 'clock'
            checkpoint.mkdir()
            destination = self.staged(root)
            real_sync = os.fsync
            added = False
            def change(descriptor):
                nonlocal added
                real_sync(descriptor)
                if not added:
                    (catalog / 'unobserved').write_bytes(b'new record after census')
                    added = True
            with patch.object(restore, 'require_stopped_owner'), patch.object(restore.os, 'fsync', change):
                with self.assertRaisesRegex(ValueError, 'custody-changed'):
                    restore.catalogs(self.client(), object(), source, destination, checkpoint)
            self.assertEqual(original.read_bytes(), b'original retained record')
            self.assertEqual((root / 'destination/catalog/original').read_bytes(), original.read_bytes())
            self.assertFalse((root / 'destination/catalog/unobserved').exists())


if __name__ == '__main__':
    unittest.main()
