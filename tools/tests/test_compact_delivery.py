"""Separate verified transfers, build decisions and operator authority."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import lsf_delivery
from tools.dev_workflow import (compact_ci, compact_package, delivery_operator as operator, delivery_policy,
                                handoff_files as files, journal, paths)
from tools.dev_workflow.common import DevError, digest, encode


class Delivery(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        self.artifact = self.root / 'artifact'
        paths.new_directory(self.artifact)

    def transfer(self):
        directory = self.artifact
        component = digest(b'wasm')
        deployment = {'metadata': {'name': 'demo', 'tenant': 'app'},
                      'spec': {'service': 'app/demo', 'release': component}}
        source = b'snapshot'
        observation = encode({'source': {'snapshotDigest': digest(source)}, 'componentDigest': component})
        layer = {'path': 'component.wasm', 'digest': component, 'size': 4, 'mediaType': 'application/wasm'}
        config = encode({'kind': 'capsule', 'componentDigest': component, 'layers': [layer]})
        manifest = encode({'config': {'digest': digest(config), 'size': len(config)}, 'layers': [layer]})
        package = {'packageDigest': digest(manifest), 'componentDigest': component,
                   'sbomInventoryDigest': digest(b'inventory')}
        receipt = encode({'observation': digest(observation), 'packageDigest': digest(manifest)})
        for name, raw in {
            'package/config.json': config, 'package/manifest.json': manifest, 'package/layers/component.wasm': b'wasm',
            'component.wasm': b'wasm', 'controller-sbom.json': b'inventory', 'source-inputs.json': source,
            'build-observation.json': observation, 'controller-packaging.json': receipt,
            'capsule.json': encode({'metadata': {'name': 'app/demo'}, 'component': {'digest': component}}),
            'deployment.json': encode(deployment), 'wit-lock.json': b'interface',
        }.items():
            files.write(directory, 'application/' + name, raw)
        files.write(directory, 'toolkit/sbom.spdx.json', b'{}')
        files.write(directory, 'toolkit/licenses/NOTICE', b'notice')
        data = {'schemaVersion': files.PROFILE, 'language': 'c', 'service': 'app/demo', 'tests': {'status': 'unverified'},
                'package': package, 'sitePackage': None, 'lock': digest(b'lock'), 'authored': digest(b'app'),
                'revision': digest(b'revision'), 'toolkit': digest(b'sdk'), 'dependencies': '', 'runtime': {},
                'interface': digest(b'interface'), 'files': files.tree(directory)}
        files.write(directory, files.INDEX, encode(data))
        trusted = files.receipt(data)
        files.write(self.root, 'trusted', encode(trusted))
        return trusted

    def test_independent_operator_never_dispatches_from_an_inspection(self):
        trusted = self.transfer()
        arguments = lsf_delivery.parser().parse_args(['inspect', str(self.artifact), '--receipt', str(self.root / 'trusted')])
        with patch('subprocess.Popen', side_effect=AssertionError):
            result = lsf_delivery.dispatch(arguments, self.root)
            self.assertEqual('verified transfer', result['stage'])
            self.assertEqual(trusted['package']['packageDigest'], result['package'])
            self.assertIsNone(result['signature'])
            self.assertIsNone(result['deployment'])
        with self.assertRaises(DevError):
            files.verify(self.artifact, {**trusted, 'identity': digest(b'other')})
        files.write(self.artifact, 'private.txt', b'not authorized')
        with self.assertRaises(DevError):
            files.verify(self.artifact, trusted)

    def test_changed_layer_cannot_be_authorized_by_rewriting_only_the_index(self):
        self.transfer()
        target = self.artifact / 'application/package/layers/component.wasm'
        target.write_bytes(b'fake')
        data = files.read(self.artifact, files.INDEX)
        data['files']['application/package/layers/component.wasm'] = files.entry(b'fake')
        (self.artifact / files.INDEX).write_bytes(encode(data))
        with self.assertRaisesRegex(DevError, 'different-package-layer'):
            files.verify(self.artifact, files.receipt(data))

    def test_paths_and_chunk_budgets(self):
        for name in ('../outside', '.env', 'a:stream', 'token\\file'):
            with self.assertRaises(DevError):
                files.validate({name: files.entry(b'')})
        if os.name == 'posix':
            (self.artifact / 'link').symlink_to(self.root)
            with self.assertRaises(DevError):
                files.tree(self.artifact)
        content = {'application/b': b'a' * (files.CHUNK + 4096), 'application/test': b'', 'application/abc': b'example'}
        index = {n: files.entry(raw) for n, raw in content.items()}

        def reply(action, args, timeout):
            if 'part' not in args:
                return {'files': index}
            chunks = []
            for part in args['part']['chunks']:
                offset = part['offset']
                data = content[part['file']][offset:offset + part['size']]
                chunks.append({'data': base64.b64encode(data).decode(), 'sha256': digest(data)})
            self.assertLessEqual(len(encode(chunks)), 4 * 1024 * 1024)
            return {'chunks': chunks}

        compact_package.receive(self.root, SimpleNamespace(call=reply), {}, lambda: None)
        self.assertTrue(all(paths.read(self.root, n) == data for n, data in content.items()))

    def test_ci_policy_is_specific_and_cannot_request_build_hooks(self):
        view = SimpleNamespace(spec=SimpleNamespace(profile='standard', service='demo'),
                               pins=SimpleNamespace(render=lambda: b'lock'))
        with patch.object(compact_ci.session, 'decisions', return_value=[
                SimpleNamespace(scope='build-tools', inputs={})]):
            with self.assertRaises(DevError):
                compact_ci.selection(view, {'backend': 'linux'})
        with self.assertRaises(DevError):
            compact_ci.selection(view, {'backend': 'ssh'})

    def test_pending_operation_never_replays_even_after_a_fresh_open(self):
        request = {'source': digest(b'a')}
        owner = journal.Journal(self.root, 'node', 'example')
        with self.assertRaises(TimeoutError):
            owner.execute('deployment', request, lambda _: (_ for _ in ()).throw(TimeoutError()))
        pending = owner.read()['pending']
        recovered = journal.Journal(self.root, 'node', 'example')
        with self.assertRaisesRegex(DevError, 'recover-original'):
            recovered.execute('deployment', request, self.fail)
        with self.assertRaisesRegex(DevError, 'original-operation-unknown'):
            recovered.recover(lambda k, key: {'category': 'success', 'data': {
                'lookup': 'DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_UNKNOWN'}})
        self.assertEqual(pending, recovered.read()['pending'])

    def test_stale_grant_and_state_require_new_plan(self):
        proposal = {'values': {}, 'rollback': None, 'target': {'generation': '2'}, 'grants': ['read']}
        for change in ({'target': {'generation': '3'}}, {'grants': ['read', 'write']}):
            with patch.object(operator, 'make', return_value={**proposal, **change}), self.assertRaises(DevError):
                operator.check_target(self.root, proposal)
        with self.assertRaises(DevError):
            operator.namespace(None, {'incarnation': 0}, {}, {})
        with self.assertRaises(DevError):
            delivery_policy.location(self.artifact / 'credentials', self.artifact)
