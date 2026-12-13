import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import sdk_dependency_qualification as qualification


class DependencyCampaignTests(unittest.TestCase):
    def setUp(self):
        self.commit = '1' * 40
        self.sha = 'sha256:' + 'b' * 64
        self.report = {
            'schemaVersion': 'latent.go.dependency-watch-qualification.v1', 'phase': 'complete', 'passed': True,
            'admission': 'explicit-signed-fixture-per-reviewed-build', 'sourceCandidate': True,
            'publisherAuthenticated': False, 'cleanHost': False, 'originalInputsRemovedBeforeCompile': True,
            'durationSeconds': 88.25, 'helper': self.sha, 'sourceProbe': self.sha, 'qualifier': self.sha,
            'deploymentCount': 3, 'stages': [{'id': stage, 'passed': True} for stage in qualification.STAGES],
            'shutdowns': [{'id': stage, 'state': 'stopped', 'watchExitCode': 0, 'cleanShutdown': True, 'reaped': True}
                          for stage in qualification.STAGES], 'private': '/tmp/not-for-export'}

    def project(self):
        return qualification.project('go', self.report, self.commit)

    def test_resolution_measures_original_commands_and_checks_the_accepted_bytes(self):
        from tools import dev_node_application_probe as probe
        from tools.application_dependencies import LOCK
        from tools.dev_workflow.common import DevError, digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            app = root / 'application'
            app.mkdir()
            candidate = root / 'candidate.json'
            raw = b'{"revision":7}'
            candidate.write_bytes(raw)
            (app / LOCK).write_bytes(raw)
            calls = []

            def author(label, *args):
                calls.append((label, *args))

            for native in (True, False):
                calls.clear()
                steps = (['native-lock'] if native else []) + ['resolve', 'review', 'offline-status']
                with patch.object(probe.time, 'monotonic_ns', side_effect=range(0, 8000, 1000)):
                    probe.review_for_watch(self.report, 'updated', author, app, candidate, native_lock=native)
                self.assertEqual([row[0] for row in calls], ['updated-' + s for s in steps])
                self.assertEqual(calls[-2][-2:], ('--expect', digest(raw)))
                row = self.report['resolutionCosts']['updated']
                self.assertEqual(row['lockBytes'], len(raw))
                self.assertEqual('nativeLockMicros' in row, native)
                self.assertEqual(row['resolveMicros'], 1)
            (app / LOCK).write_bytes(raw + b' ')
            with self.assertRaises(DevError):
                probe.review_for_watch(self.report, 'removed', author, app, candidate, native_lock=False)
            self.assertNotIn('removed', self.report['resolutionCosts'])

    def test_progress_requires_all_three_verified_hits_from_the_same_frontend_source(self):
        self.assertEqual(self.project()['status'], 'signed-builds')
        self.report['offlineTransfer'] = {'lock': self.sha, 'objects': self.sha, 'snapshot': self.sha,
                                          'recipe': self.sha, 'artifacts': 2, 'bytes': 128}
        self.assertEqual(self.project()['status'], 'offline-builds')
        self.report['packagedFrontend'] = {'sourceCommit': self.commit, 'build': self.sha,
                                            'executable': self.sha, 'files': 150, 'bytes': 1000000}
        self.assertEqual(self.project()['status'], 'packaged-builds')
        costs = {'elapsedMicros': 50, 'compileMicros': 5, 'componentBytes': 12, 'snapshotBytes': 50}
        runtime = {'deployMicros': 200, 'firstClientMicros': 40, 'warmClientMicros': 30,
                   'firstRssBytes': 1024, 'firstPeakRssBytes': 2048, 'firstThreads': 4,
                   'warmRssBytes': 2048, 'warmPeakRssBytes': 4096, 'warmThreads': 4}
        self.report['buildCosts'] = {
            stage: {'source': self.sha, 'recipe': self.sha, 'component': self.sha, 'buildKey': 'sha256:' + str(i) * 64,
                    'fresh': costs, 'runtime': runtime, 'reused': {**costs, 'compileMicros': 0}}
            for i, stage in enumerate(qualification.STAGES)}
        value = self.project()
        self.assertEqual(value['status'], 'passed')
        self.assertNotIn('/tmp/', json.dumps(value))
        self.assertEqual(value['builds']['updated']['runtime'], runtime)
        measured = dict(lock=self.sha, lockBytes=87, nativeLockMicros=1111, resolveMicros=42,
                        reviewMicros=51, offlineMicros=73)
        for stage in qualification.STAGES:
            self.report['buildCosts'][stage]['resolution'] = dict(measured)
        self.assertEqual(self.project()['builds']['updated']['resolution'], measured)
        with patch.dict(self.report['buildCosts']['initial']['resolution'], lock='sha256:' + '3' * 64):
            with self.assertRaisesRegex(ValueError, 'reviewed lock'):
                self.project()
        with patch.dict(self.report['buildCosts']['removed']):
            del self.report['buildCosts']['removed']['resolution']
            with self.assertRaisesRegex(ValueError, 'reviewed lock'):
                self.project()
        from tools.sdk_runtime_costs import FIELDS
        start = dict.fromkeys(FIELDS, 0)
        start.update(broker_session_limit=128, broker_reusable_session_slots=128)
        end = dict(start, broker_store_reuse_reports=1, closed_runtime_timers_peak_sum=2,
                   closed_runtime_retired_roots=1)
        with patch.dict(runtime, warmBroker={'before': start, 'after': end}):
            warm = self.project()['builds']['updated']['runtime']['warmOwnership']
            self.assertEqual(warm['peakSums']['timers'], 2)
            self.assertEqual(warm['lifecycleRoots']['retired'], 1)
            from tools.sdk_runtime_costs import MEMORY
            with patch.dict(start, dict.fromkeys(MEMORY, 0)), patch.dict(end, dict(zip(MEMORY, [1, 1, 500, 300]))):
                memory = self.project()['builds']['updated']['runtime']['warmOwnership']['nativeMemory']
                self.assertEqual(memory, {'releasedLedgers': 1, 'reservedPeakSumBytes': 500,
                                          'confirmedPeakSumBytes': 300})
                for key, wrong in zip(MEMORY, [2, 0, 100, 800]):
                    with patch.dict(end, {key: wrong}), self.assertRaises(ValueError):
                        self.project()
            with patch.dict(end, broker_store_quarantine_reports=1), self.assertRaises(ValueError):
                self.project()
            with patch.dict(end, runtime_timers=1), self.assertRaises(ValueError):
                self.project()
        sample = dict(cpuFuel=22, peakMemoryBytes=1234, wallTimeMicros=45, childCalls=0, outboundRequests=0)
        with patch.dict(runtime, firstConsumption=sample), self.assertRaisesRegex(ValueError, 'incomplete'):
            self.project()
        with patch.dict(runtime, firstConsumption=sample, warmConsumption={**sample, 'cpuFuel': 21}):
            self.assertEqual(self.project()['builds']['initial']['runtime']['warmConsumption']['cpuFuel'], 21)
            with patch.dict(sample, outboundRequests=1), self.assertRaisesRegex(ValueError, 'dispatch'):
                self.project()
        with patch.dict(runtime, warmRssBytes=5120), self.assertRaisesRegex(ValueError, 'peak'):
            self.project()
        self.report['buildCosts']['removed']['reused']['componentBytes'] += 1
        with self.assertRaisesRegex(ValueError, 'cache hit'):
            self.project()
        self.report['packagedFrontend']['sourceCommit'] = '2' * 40
        with self.assertRaisesRegex(ValueError, 'checkout'):
            self.project()

    def test_offline_transfer_requires_both_rejections_when_reported(self):
        reasons = ['dependency-lock-identity-mismatch', 'dependency-artifact-integrity']
        self.report['offlineTransfer'] = {'lock': self.sha, 'objects': self.sha, 'snapshot': self.sha,
                                          'recipe': self.sha, 'bytes': 4096, 'artifacts': 2, 'refusals': reasons}
        self.assertEqual(self.project()['transfer']['refusals'], reasons)
        reasons.pop()
        with self.assertRaisesRegex(ValueError, 'refusal'):
            self.project()

    def test_unreaped_work_cannot_pass(self):
        self.report['shutdowns'][1]['reaped'] = False
        with self.assertRaisesRegex(ValueError, 'shutdown'):
            self.project()

    def test_project_only_reports_the_original_runtime_and_owner_limits(self):
        self.assertNotIn('runtimeProfile', self.project())
        self.report.update(runtimeProfile='go-component-activation-v3')
        self.assertNotIn('runtimeLimits', self.project())
        limits = dict.fromkeys(qualification.CAPACITIES, 4)
        self.report.update(runtimeLimits=limits)
        self.assertEqual(self.project()['runtimeLimits'], limits)
        for extra in ({'tasks': True}, {'tenant': 'foreign'}, {'nativeOwners': -1}):
            with patch.dict(limits, extra), self.assertRaises(ValueError):
                self.project()
        with patch.dict(self.report, runtimeProfile='runtime-managed'), self.assertRaises(ValueError):
            self.project()
        worker = {'workerProfile': {'profile': 'rust-standard-owned-thread-v1'}, 'runtimeLimits': limits}
        self.assertEqual(qualification.runtime_selection('rust', worker)['runtimeLimits'], limits)
        with self.assertRaises(ValueError):
            qualification.runtime_selection('typescript', {**worker, 'runtimeProfile': 'spidermonkey-public-sync-v1'})

    def test_failed_or_missing_language_cannot_complete(self):
        run = {'id': 42, 'repository': {'full_name': qualification.actions.REPOSITORY},
               'path': '.github/workflows/developer-tools.yml', 'event': 'pull_request',
               'head_sha': self.commit, 'conclusion': 'failure'}
        job = {'id': 7, 'run_id': 42, 'run_attempt': 2, 'name': 'Guest tool bundle and maintained application builds (go)',
               'status': 'completed', 'conclusion': 'failure'}
        with patch.object(qualification.actions, 'api', side_effect=[
                json.dumps(run), json.dumps({'total_count': 1, 'jobs': [job]}),
                json.dumps({'total_count': 0, 'artifacts': []})]):
            result = qualification.collect(42, self.commit)
        self.assertFalse(result['complete'])
        self.assertEqual(result['languages']['go']['status'], 'failure')
        self.assertEqual(result['languages']['rust']['status'], 'not-run')

    def test_samples_preserve_separate_heads_and_do_not_claim_one_workflow(self):
        samples = [('go', '31', self.commit), ('c', '32', '2' * 40)]
        runs = [dict(head=sha, checkout=sha, run=int(run), workflowConclusion='success',
                     languages={name: {'status': 'passed'}}) for name, run, sha in samples]
        with patch.object(qualification, 'collect', side_effect=runs):
            report = qualification.compare(samples)
        self.assertTrue(report['samplesPassed'])
        self.assertNotIn('complete', report)
        self.assertIn('typescript', report['missing'])
        self.assertEqual(report['languages']['c']['head'], '2' * 40)
        with self.assertRaises(ValueError):
            qualification.compare(samples * 2)
        runs[0]['workflowConclusion'] = 'failure'
        with patch.object(qualification, 'collect', side_effect=runs):
            self.assertFalse(qualification.compare(samples)['samplesPassed'])
