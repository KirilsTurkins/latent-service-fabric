"""Qualification ownership seams; these mocked child results are not compiler proof."""
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import json
from tools import qualify_typescript_standard_clocks as qualification
from tools.rust_capsule_project import inventory, snapshot


class ClockQualification(unittest.TestCase):
    def test_clock_job_requires_same_user_namespace_setup_as_original_isolated_compiler(self):
        from tools.ci_lane_inventory import workflow_model
        from tools.rust_capsule_project import ROOT
        jobs = workflow_model((ROOT/'.github/workflows/typescript-guest.yml').read_text(encoding='utf-8'))['jobs']
        original = next(step['run'] for step in jobs['boundary']['steps']
                        if step.get('name') == 'Install captured JavaScript compiler namespace').splitlines()
        selected = next(step['run'] for step in jobs['standard-clocks']['steps']
                        if step.get('name') == 'Install original isolated compiler prerequisites').splitlines()
        self.assertEqual(selected[:len(original)], original)
        self.assertIn('sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0', original)

    def test_clock_and_retirement_jobs_consume_matching_compiler_products(self):
        from tools.ci_lane_inventory import workflow_model
        from tools.rust_capsule_project import ROOT
        jobs = workflow_model((ROOT/'.github/workflows/typescript-guest.yml').read_text(encoding='utf-8'))['jobs']
        for name in ('standard-clocks', 'runtime-retirement'):
            job = jobs[name]
            self.assertEqual(set(job['needs']), {'boundary', 'promise-library'})
            downloads = {step['with']['name'] for step in job['steps']
                         if step.get('uses', '').startswith('actions/download-artifact')}
            self.assertEqual(downloads, {'typescript-source-splicer-input-${{ github.sha }}',
                                         'typescript-clock-engine-input-${{ github.sha }}',
                                         'typescript-fetch-native-input-${{ github.sha }}'})
            self.assertFalse(any('run-id' in step.get('with', {}) for step in job['steps']))
        scratch = next(step for step in jobs['boundary']['steps']
                       if 'tools/qualify_typescript_scratch_refusals.py' in step.get('run',''))
        self.assertIn('inputs.qualify-scratch-refusals', scratch['if'])
        for tool in ('capsule_contracts','package'):
            self.assertIn('typescript-capsule-dependencies/native-binaries/examples-'+tool, scratch['run'])

    def test_clock_engine_requires_current_sdk_profile_and_core(self):
        from tools.tests.test_typescript_runtime_profile import TypeScriptRuntimeProfileTests
        from tools.rust_capsule_project import ROOT, digest, read_file
        from tools.typescript_guest.activation_engine import engine_input_paths
        from tools.typescript_guest.runtime_profile import CLOCK_PROFILE
        receipt, raw, _, _ = TypeScriptRuntimeProfileTests().engine()
        paths = engine_input_paths(CLOCK_PROFILE)
        sdk = {path: read_file(ROOT/path) for path in paths}
        receipt.update(profile=CLOCK_PROFILE,
                       runtimeWitDigest=digest(read_file(ROOT/'wit/platform/activation-runtime/package.wit')),
                       sdkInputs=[{'path': name, 'digest': digest(data), 'size': len(data)}
                                  for name, data in sorted(sdk.items())])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            core, envelope = root/'engine.wasm', root/'engine-input.json'
            core.write_bytes(raw)
            envelope.write_text(json.dumps(receipt))
            self.assertEqual(qualification.engine_inputs(root)[2]['sdkInputs'], len(sdk))
            core.write_bytes(raw+b'x')
            with self.assertRaisesRegex(ValueError, 'core-identity'):
                qualification.engine_inputs(root)
            core.write_bytes(raw)
            receipt['sdkInputs'].pop()
            envelope.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'sdk-source-mismatch'):
                qualification.engine_inputs(root)

    def test_owned_child_failure_restores_exact_original_application_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary);project = root/'app';(project/'src').mkdir(parents=True)
            original = b'export const api = {};\n';source = project/'src/main.ts';source.write_bytes(original)
            output = root/'out';output.mkdir()
            with patch('tools.qualify_typescript_standard_clocks.run_bounded_result',
                       side_effect=subprocess.TimeoutExpired('owned-clock-fixture', 300)):
                with self.assertRaises(subprocess.TimeoutExpired):
                    qualification.snapshot_controls(project, root/'engine.wasm', root/'engine-input.json', root/'compiler',
                        {'capsule_contracts': root/'contracts', 'package': root/'package'}, root/'tools', output)
            self.assertEqual(source.read_bytes(), original)

    def test_both_snapshot_forms_bind_same_engine_and_preserve_source_without_treating_them_as_passed_components(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary);project = root/'app';(project/'src').mkdir(parents=True)
            source = project/'src/main.ts';source.write_bytes(b'export const api = {};\n')
            before = inventory(snapshot(project));output = root/'out';output.mkdir()
            calls = []
            def child(arguments, **options):
                calls.append((arguments, options, source.read_bytes()))
                artifact = Path(arguments[arguments.index('--output')+1]);artifact.mkdir()
                (artifact/'source-inputs.json').write_bytes(inventory(snapshot(project)))
                (artifact/'BUILD-FAILED.json').write_bytes(b'{}\n')
                return SimpleNamespace(returncode=1, stdout=b'', stderr=b'bounded public fixture')
            with patch('tools.qualify_typescript_standard_clocks.run_bounded_result', side_effect=child), \
                    patch('tools.qualify_typescript_dependency_refusals.observed_refusal', return_value={'status': 'refused', 'successfulComponentProduced': False}):
                rows = qualification.snapshot_controls(project, root/'engine.wasm', root/'engine-input.json', root/'compiler',
                    {'capsule_contracts': root/'contracts', 'package': root/'package'}, root/'tools', output)
            self.assertEqual(inventory(snapshot(project)), before)
            self.assertEqual([r['observationForm'] for r in rows], ['direct', 'reference'])
            self.assertTrue(all(r['successfulComponentProduced'] is False for r in rows))
            for arguments, options, body in calls:
                self.assertEqual(arguments[arguments.index('--runtime-engine')+1], str(root/'engine.wasm'))
                self.assertEqual(arguments[arguments.index('--runtime-engine-receipt')+1], str(root/'engine-input.json'))
                self.assertEqual(arguments[arguments.index('--runtime-splicer')+1], str(root/'compiler/splicer'))
                self.assertEqual(arguments[arguments.index('--runtime-splicer-receipt')+1],
                                 str(root/'compiler/splicer-input.json'))
                self.assertEqual(options['timeout_seconds'], 300)
                self.assertIn(b'Date.now', body)


if __name__ == '__main__':
    unittest.main()
