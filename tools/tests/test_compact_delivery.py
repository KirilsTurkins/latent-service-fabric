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
from tools.dev_workflow import (compact_ci, compact_cli, compact_package, compact_portable,
                                delivery_operator as operator, delivery_policy, handoff_files as files,
                                helper_handoff, journal, paths)
from tools.dev_workflow.common import DevError, HOST_ABI, digest, encode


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


class Portable(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        self.names = {'component': 'output/component.wasm', 'capsule': 'output/capsule.json',
                      'contracts': 'output/contracts.json'}
        self.manifest = {'artifacts': {**self.names, 'packageRoot': 'output/package'}, 'hostAbi': HOST_ABI}
        self.view = SimpleNamespace(spec=SimpleNamespace(profile='standard'), identity=digest(b'original'), access=None,
            descriptor=self.manifest, pins=SimpleNamespace(manifest=digest(b'kit')),
            cases=[{'id': 'case-1', 'expect': {'category': 'success'}}], locations={'case-1': 3},
            files={'tests/scenarios.json': b'{}', 'app/handler.c': b'never included'})
        self.install = {'backend': 'wsl2' if os.name == 'nt' else 'linux', 'source': '1' * 40,
                        'frontendManifest': digest(b'frontend')}

    def test_decision_is_distinct_and_exact(self):
        choice = compact_portable.decision(self.view, self.install)
        self.assertEqual(choice.scope, 'portable')
        self.view.identity = digest(b'edit')
        self.assertNotEqual(choice, compact_portable.decision(self.view, self.install))
        for change in ({'backend': 'ssh'}, {'frontendManifest': None}):
            with self.assertRaises(DevError):
                compact_portable.decision(self.view, {**self.install, **change})
        self.view.access = object()
        with self.assertRaises(DevError):
            compact_portable.decision(self.view, self.install)
        self.view.access = None
        self.view.spec.profile = 'transaction'
        with self.assertRaises(DevError):
            compact_portable.decision(self.view, self.install)
        with self.assertRaises(SystemExit):
            compact_cli.parser().parse_args(['test', '--portable', '--native'])

    def test_helper_exposes_only_fixed_accepted_outputs(self):
        package = {k: digest(k.encode()) for k in ('componentDigest', 'packageDigest', 'sbomInventoryDigest')}
        receipt = {'buildKey': digest(b'key'), 'package': package, 'artifacts': {'component': package['componentDigest']}}
        request = {'build': receipt['buildKey'], 'site': None, 'portable': True}
        with patch.object(helper_handoff.state, 'load', return_value={'descriptor': self.manifest}), \
                patch.object(helper_handoff.build, 'accepted', return_value=(self.root, receipt)):
            entries, product, site = helper_handoff.selection(self.root, request)
            self.assertEqual(set(entries), {'application/' + n for n in self.names.values()})
            self.assertEqual(package, product)
            self.assertIsNone(site)
            for change in ({'site': digest(b'site')}, {'build': digest(b'old')}, {'provider': True}):
                with self.assertRaises(DevError):
                    helper_handoff.selection(self.root, {**request, **change})
            self.manifest['artifacts']['contracts'] = 'output/logs/private'
            with self.assertRaises(DevError):
                helper_handoff.selection(self.root, request)

    def test_unsupported_is_not_a_pass_and_wrong_bytes_never_reach_the_host(self):
        choice = compact_portable.decision(self.view, self.install)
        owner = SimpleNamespace(root=self.root, decisions=[choice], view=self.view, check=lambda: None,
                                installation=self.install, connection=None)
        values = {k: digest(v.encode()) for k, v in self.names.items()}
        accepted = {'artifacts': values, 'buildKey': digest(b'key')}
        index = {'application/' + name: {'sha256': values[k]} for k, name in self.names.items()}
        def receive(destination, connection, selection, check, *, reserve):
            self.assertFalse((destination / 'suite/app').exists())
            reserve(index)
            return {'package': {'componentDigest': values['component']}}
        report = {'environment': 'portable', 'passed': True, 'cleanup': 'no-native-host-started',
            'identity': {'artifacts': values, 'productionNode': False}, 'excludedChecks': ['deployment'],
            'results': [{'id': 'case-1', 'status': 'unsupported', 'required': False}]}
        with patch.object(compact_portable.portable, 'execute', return_value=report) as execute, \
                patch.object(compact_portable.compact_store, 'frontend_tool', return_value=Path('host')), \
                patch.object(compact_package, 'receive', receive):
            result = compact_portable.exercise(owner, accepted, ['case-1'])
            self.assertFalse(result['passed'])
            self.assertEqual(result['environment'], 'portable')
            self.assertFalse(result['productionNode'])
            self.assertEqual('lsf test --portable case-1', result['tests'][0]['reproduce'])
            self.assertEqual(3, result['tests'][0]['line'])
            index['application/output/contracts.json']['sha256'] = digest(b'substitution')
            with self.assertRaises(DevError):
                compact_portable.exercise(owner, accepted, [])
            self.assertEqual(execute.call_count, 1)
        self.assertFalse(list(self.root.iterdir()))
