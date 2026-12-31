"""Exercise each HTTP producer's pins and the tenant-specific authority stages."""
import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import go_http_tenant_native_products, http_phase_native_products, java_phase_native_products
from tools import http_tenant_native_products as native
from tools import sdk_native_products_reader as reader
from tools.phase2_operator_process import WorkflowError


PRODUCERS = (
    (java_phase_native_products, 493314, 5),
    (http_phase_native_products, 493748, 6),
    (go_http_tenant_native_products, 495787, 10),
    (native, 496929, 12),
)


class HttpTenantNativeProducts(unittest.TestCase):
    def test_independent_entry_points_and_pins(self):
        for package, _, stages in PRODUCERS:
            with self.subTest(source=package.SOURCE), tempfile.TemporaryDirectory() as temporary:
                completed = subprocess.run([sys.executable, '-B', package.__file__, '--help'],
                    cwd=temporary, env={**os.environ, 'PYTHONPATH': ''}, capture_output=True, timeout=10)
                self.assertEqual(completed.returncode, 0, completed.stderr.decode())
                self.assertIn(b'--output', completed.stdout)
                self.assertEqual(list(Path(temporary).iterdir()), [])
                current = package.READER
                self.assertEqual(len(current.stages), stages)
                self.assertEqual(current.source, package.SOURCE)
                self.assertEqual(current.artifact, package.ARTIFACT)
                self.assertEqual(current.receipts, package.RECEIPTS)
                self.assertEqual(set(package.native_products(Path('prepared'))),
                    {'latent', 'latentd', 'package', 'capsule_contracts', 'capsule_authoring'})
                with patch.object(current, 'artifact', None), patch.object(reader, 'api') as api:
                    with self.assertRaisesRegex(WorkflowError, 'completed-producer-pins-required'):
                        current._official_artifact()
                    api.assert_not_called()

    def test_exact_git_materials_bind_v7_and_all_three_auxiliary_trees(self):
        for package, size, _ in PRODUCERS:
            with self.subTest(source=package.SOURCE):
                materials = package._git_materials()
                self.assertEqual(len(materials), 114)
                self.assertEqual(sum(row['bytes'] for row in materials.values()), size)
                self.assertEqual(materials['wit/host-abi-phase3-v7.json']['sha256'],
                    'sha256:e4f5211dbb2ced0c32ad112ed8ca589df2e3f107149e20a588549157e680a7b0')
                for prefix in ('wit/', 'schemas/', 'examples/echo-contract/wit/'):
                    self.assertTrue(any(name.startswith(prefix) for name in materials))


class HttpOperationalAuthorityTuple(unittest.TestCase):
    def test_fixed_successful_origin_cannot_be_replaced_by_prior_failed_consumer_tuple(self):
        run = {'id': native.RUN, 'head_sha': native.SOURCE, 'path': reader.WORKFLOW,
            'event': 'push', 'head_branch': native.BRANCH, 'status': 'completed', 'conclusion': 'success'}
        job = {'id': native.JOB, 'run_id': native.RUN, 'head_sha': native.SOURCE,
            'name': 'Build and retain five source-bound native products',
            'status': 'completed', 'conclusion': 'success'}
        artifact = {**native.ARTIFACT, 'name': 'sdk-native-products-'+native.SOURCE,
            'expired': False, 'workflow_run': {'id': native.RUN, 'head_sha': native.SOURCE}}
        headers = [run, job, {'total_count': 1, 'artifacts': [artifact]}]
        with patch.object(reader, 'api', side_effect=copy.deepcopy(headers)):
            self.assertEqual(native.READER._official_artifact(), artifact)
        for field in ('run-source', 'job-source', 'artifact-source', 'old-artifact', 'old-branch'):
            changed = copy.deepcopy(headers)
            if field == 'run-source': changed[0]['head_sha'] = '6f5f180136d140ac670561695260f71514781015'
            if field == 'job-source': changed[1]['head_sha'] = '6f5f180136d140ac670561695260f71514781015'
            if field == 'artifact-source': changed[2]['artifacts'][0]['workflow_run']['head_sha'] = '6f5f180136d140ac670561695260f71514781015'
            if field == 'old-artifact': changed[2]['artifacts'][0]['id'] = 12275691963
            if field == 'old-branch': changed[0]['head_branch'] = 'fix/http-phase-unused-nominal-type-20261020'
            with self.subTest(field=field), patch.object(reader, 'api', side_effect=changed), self.assertRaises(WorkflowError):
                native.READER._official_artifact()

    def test_both_new_authority_controls_are_mandatory_not_a_ten_stage_downgrade(self):
        stages = ('phase-operational-metadata-controls', 'phase-operational-binding-controls')
        self.assertEqual(native.STAGES[-2:], stages)
        self.assertEqual(len(native.STAGES), 12)
        identity = {'sha256': 'sha256:'+'1'*64, 'bytes': 1}
        source = {'sha256': 'sha256:'+'2'*64, 'files': 1, 'bytes': 1}
        snapshot = {'native': source, 'materials': {}}
        record = {'schemaVersion': 'latent.sdk.native-products.v1', 'status': 'built',
            'sourceRevision': native.SOURCE, 'source': source, 'materials': {},
            'compiler': 'rustc 1.97.1 (fixed test compiler)',
            'products': {name: identity for name in reader.PRODUCTS},
            'commands': [{'stage': stage, 'exitCode': 0, 'seconds': 1} for stage in native.STAGES],
            'profile': 'normal-managed-guest-default-features', 'signedQualification': False,
            'guestComponentsCompiled': False, 'historicalReceiptRewritten': False}
        native.READER.validate_record(record, snapshot, source, {})
        for stage in stages:
            for mutation in ('missing', 'failed', 'renamed'):
                changed = copy.deepcopy(record)
                row = next(row for row in changed['commands'] if row['stage'] == stage)
                if mutation == 'missing': changed['commands'].remove(row)
                if mutation == 'failed': row['exitCode'] = 1
                if mutation == 'renamed': row['stage'] = 'phase-nominal-type-owner-controls'
                with self.subTest(stage=stage, mutation=mutation), self.assertRaises(WorkflowError):
                    native.READER.validate_record(changed, snapshot, source, {})
