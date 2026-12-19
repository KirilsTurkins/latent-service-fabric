"""Exercise client profiles and ownership without contacting a node or package registry."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from tools.dev_workflow import compact_client as client, compact_connection as connection, paths
from tools.dev_workflow.common import DevError


class ClientProject(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        base = Path(scope.name).resolve()
        self.store = base / 'private'
        self.app = base / 'client'
        paths.new_directory(self.store)
        paths.new_directory(self.app)
        self.file = base / 'service.toml'
        self.selection = {'format': 1, 'contract': client.API, 'service': 'examples/order-draft-c-alice',
                          'incarnation': '1', 'endpoint': 'http://127.0.0.1:9452',
                          'runtime': 'sha256:' + '7' * 64, 'publication': 'publication:sha256:' + '1' * 64}

    def choose(self, **options):
        args = SimpleNamespace(action='connect', endpoint=None, route=None, publication=None, incarnation=None,
                               runtime_sha256=None, connection_file=self.file)
        values = {**self.selection, **options}
        self.file.write_bytes(''.join(f'{key} = {value!r}\n' for key, value in values.items()).encode())
        connection.read_selection(args, self.app, client.API)
        connection.validate(args)
        return args

    def test_operator_controls_exact_connection_not_credential(self):
        chosen = self.choose()
        self.assertEqual(chosen.route, 'order-draft-c-alice')
        self.assertEqual(chosen.runtime_sha256, self.selection['runtime'])
        for changes in ({'contract': 'different'}, {'service': 'other/service'}, {'incarnation': '0'},
                        {'publication': 'current'}, {'runtime': ''}, {'credential': 'rejected'}):
            with self.subTest(fields=list(changes)), self.assertRaises(DevError):
                self.choose(**changes)
        with self.assertRaises(DevError):
            connection.read_selection(chosen, self.app, client.API)

    def test_generated_client_cleanup_never_claims_an_edited_file_or_clone(self):
        files = {'main.go': b'user source', client.LOCK: b'locked'}
        for name, value in files.items():
            paths.write_new(self.app / name, value)
        with self.assertRaises(DevError):
            connection.remove(self.store, self.app, 'main.go', client.LOCK, False)
        connection.created(self.store, self.app, files)
        self.assertTrue(connection.remove(self.store, self.app, 'main.go', client.LOCK, False)['preview'])
        self.assertEqual(paths.read(self.app, 'main.go'), files['main.go'])
        (self.app / 'main.go').write_bytes(b'changed handler')
        with self.assertRaises(DevError):
            connection.remove(self.store, self.app, 'main.go', client.LOCK, True)
        self.assertEqual(paths.read(self.app, client.LOCK), files[client.LOCK])

    def test_only_owned_samples_removed(self):
        files = {'main.go': b'example', client.LOCK: b'lock'}
        for name, value in files.items():
            paths.write_new(self.app / name, value)
        paths.write_new(self.app / 'README.md', b'mine')
        connection.created(self.store, self.app, files)
        if os.name == 'posix':
            connection.remove(self.store, self.app, 'main.go', client.LOCK, True)
            self.assertEqual(list(self.app.iterdir()), [self.app / 'README.md'])
        else:
            with self.assertRaisesRegex(DevError, 'client-cleanup-requires-linux'):
                connection.remove(self.store, self.app, 'main.go', client.LOCK, True)
            self.assertEqual({p.name for p in self.app.iterdir()}, {*files, 'README.md'})
