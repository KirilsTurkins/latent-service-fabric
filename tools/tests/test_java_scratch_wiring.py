"""Owning Java packet wiring; source controls do not qualify filesystem errors."""
import unittest

from tools.ci_lane_inventory import workflow_model
from tools.rust_capsule_project import ROOT


def historical_gradle_transport(job, count):
    """Match only the bounded Gradle retry change before historical comparisons."""
    prefix = 'curl --fail --location --retry 3 '
    extra = '--retry-all-errors --retry-max-time 240 '
    suffix = '--max-time 180 \\\n  https://services.gradle.org/distributions/gradle-'
    current = prefix + extra + suffix
    downloads = [step for step in job['steps'] if 'services.gradle.org/distributions/' in step.get('run', '')]
    if len(downloads) != count or any(step['run'].count(current) != 1 for step in downloads):
        raise AssertionError('java-gradle-download-retry-selection')
    for step in downloads:
        step['run'] = step['run'].replace(current, prefix + suffix, 1)


def model():
    return workflow_model((ROOT/'.github/workflows/java-guest-feasibility.yml').read_text(encoding='utf-8'))


class JavaScratchWiring(unittest.TestCase):
    def test_scratch_is_explicit_and_keeps_the_normal_parent(self):
        selected = model()
        selector = selected['on']['workflow_dispatch']['inputs']['qualify-scratch-refusals']
        self.assertEqual(selector['type'], 'boolean')
        self.assertIs(selector['default'], False)
        jobs = selected['jobs']
        self.assertEqual(jobs['scratch-refusals']['needs'], 'compiler-component')
        self.assertNotIn('inputs.qualify-scratch-refusals', jobs['compiler-component']['if'])
        self.assertIn('!inputs.qualify-scratch-refusals', jobs['dependency-ingestion']['if'])

    def test_public_bundle_is_from_this_same_normal_run_and_original_native_directory(self):
        jobs = model()['jobs']
        steps = jobs['compiler-component']['steps']
        qualified = next(index for index, step in enumerate(steps) if step.get('name') ==
            'Qualify standalone Java projects, nine SDK components, signed node and printed guide')
        index = next(index for index, step in enumerate(steps) if step.get('name') ==
            'Export only exact normal public prerequisites for the separate Java scratch packet')
        self.assertEqual(index, qualified + 1,
            'freeze the observed binaries before later Cargo work can overwrite target/debug')
        export, upload = steps[index:index+2]
        self.assertEqual(upload.get('name'), 'Retain verified normal Java products without keys or compiler caches')
        self.assertIn('--export-bundle --language java', export['run'])
        self.assertIn('--native-qualification "$RUNNER_TEMP/java-capsule-authoring"', export['run'])
        self.assertIn('--native-directory "$GITHUB_WORKSPACE/target/debug"', export['run'])
        self.assertEqual(upload['with']['name'], 'java-scratch-prepared-${{ github.sha }}')
        child = jobs['scratch-refusals']
        download = next(s for s in child['steps'] if 'download-artifact@' in s.get('uses', ''))
        self.assertEqual(download['with']['name'], upload['with']['name'])
        self.assertNotIn('run-id', download['with'])
        self.assertEqual(download['with']['path'], '${{ runner.temp }}/java-scratch-prepared')

    def test_separate_twenty_minute_child_does_not_build_a_host_or_install_rust(self):
        child = model()['jobs']['scratch-refusals']
        self.assertEqual(child['needs'], 'compiler-component')
        self.assertEqual(child['timeout-minutes'], 20)
        self.assertFalse(any('rust' in s.get('uses', '') for s in child['steps']))
        commands = '\n'.join(s.get('run', '') for s in child['steps'])
        self.assertNotIn('cargo ', commands)
        self.assertIn('tools/qualify_sdk_scratch.py --language java', commands)
        self.assertIn('--wasi-sdk "$RUNNER_TEMP/wasi-sdk-29.0-x86_64-linux"', commands)
        self.assertIn('--native-qualification "$RUNNER_TEMP/java-scratch-prepared"', commands)
        self.assertNotIn('--runtime-profile', commands)
        self.assertIn('install --yes bubblewrap', commands)
        self.assertIn('sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0', commands)
        retained = child['steps'][-1]
        self.assertEqual(retained['if'], 'always()')
        for name in ('FAILED.json', 'compatibility-execution-report.json', 'node/workflow.json', 'node/controls/*.json'):
            self.assertIn('/java-scratch-refusals/'+name, retained['with']['path'])

    def test_child_jobs_share_the_parent_jdk_and_download_checksums(self):
        jobs = model()['jobs']

        def compiler(job):
            steps = jobs[job]['steps']
            java, = [row for row in steps if row.get('uses', '').startswith('actions/setup-java@')]
            install, = [row['run'] for row in steps if 'services.gradle.org/distributions/' in row.get('run', '')]
            self.assertIn('--retry-all-errors --retry-max-time 240', install)
            checksums = [line.strip() for line in install.splitlines() if 'sha256sum --check' in line]
            self.assertEqual(len(checksums), 2)
            return java, checksums

        parent = compiler('compiler-component')
        for child in ('scratch-refusals', 'resource-conformance'):
            with self.subTest(child=child):
                self.assertEqual(compiler(child), parent)
                wasm, = [step for step in jobs[child]['steps']
                         if step.get('uses', '').startswith('bytecodealliance/actions/wasm-tools/setup@')]
                self.assertIn('wasm-tools ' + wasm['with']['version'] + ' (',
                              ' '.join(step.get('run', '') for step in jobs['compiler-component']['steps']))


if __name__ == '__main__': unittest.main()
