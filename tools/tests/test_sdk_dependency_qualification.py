import io
import json
import zipfile
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import sdk_dependency_qualification as qualification
from tools import sdk_packaged_installation as packaged


class PackagedInstallationTests(unittest.TestCase):
    source = '3' * 40
    digest = 'sha256:' + '7' * 64

    def app(self):
        return dict(tools=dict(publisherAuthenticated=True, sourceCommit=self.source), helperSha256=self.digest,
                    tests=dict(passed=True, results=[dict(id='hello', status='passed', category='success',
                                                         payloadSha256=self.digest)]),
                    project='/private/local-project')

    def test_windows_compares_portable_with_wsl_without_copying_private_paths(self):
        apps = {name: self.app() for name in qualification.LANGUAGES}
        for app in apps.values():
            app['portable'] = dict(app['tests'], environment='portable', cleanup='owned-native-host-reaped')
        report = dict(languages=apps, distroAfterPurge=dict(registered=False),
                      portableExecution='native-windows-after-owned-wsl-distribution-purge')
        result = packaged.windows(report, self.source, qualification.LANGUAGES)
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(len(result['applications']), 6)
        self.assertEqual(result['outsideRustProject'], {'status': 'not-run'})
        apps['go']['portable']['results'] = []
        with self.assertRaises(ValueError):
            packaged.windows(report, self.source, qualification.LANGUAGES)

    def test_wsl_outside_application_requires_its_own_component_and_snapshot(self):
        item = self.app()
        old = 'sha256:' + '3' * 64
        transfer = dict.fromkeys(('recipe', 'snapshot', 'objects', 'platformLock', 'lock'), self.digest)
        item.update(profile={'admission': 'trusted-local'}, authoredSource={'app/sdk-lock.json': self.digest},
                    build={'recipe': old, 'artifacts': {'component': old}})
        outside = item['outsideProject'] = dict(
            passed=True, greeting='From local crates, Ada!', shutdown=dict(reaped=True),
            tests=dict(passed=True, results=item['tests']['results'] * 3),
            transfer=dict(transfer, artifacts=2, bytes=123), deployment=dict(componentDigest=self.digest),
            build=dict(source=self.digest, recipe=self.digest, artifacts=dict(component=self.digest)))
        result = packaged.outside_project(item, self.source)
        self.assertEqual((result['status'], result['nodeCases']), ('passed', 3))
        for name, field in (('build', 'source'), ('deployment', 'componentDigest'), ('transfer', 'platformLock')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                packaged.outside_project({**item, 'outsideProject': {
                    **outside, name: {**outside[name], field: old}}}, self.source)

    def test_recovery_keeps_uncertain_effects_and_private_journals_separate(self):
        report = dict(phase='complete', distroStopped=dict(running=False), workspaces={},
                      concurrent=dict(actorUnchanged=True, controllerUnchanged=True))
        journal = {'pending': 'private-id'}
        for kind, code in [('expiry', 'original-activation-receipt-unavailable-no-replay'),
                           ('unknown', 'original-operation-unknown-or-expired-no-replay')]:
            report['workspaces'][kind] = dict(self.app(), shutdown=dict(reaped=True), retainedJournal=journal)
            report[kind] = dict(otherWorkspaceDeploymentUnchanged=True, noReplay=dict(
                effectReplay=False, sameOriginalRetained=True, recovery=dict(code=code, uncertain=True),
                journalBefore=journal, journalAfter=journal))
        result = packaged.recovery(report, self.source)
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(set(result['cases']), {'expiry', 'unknown'})
        for key, value in [('journalAfter', {}), ('effectReplay', True), ('sameOriginalRetained', False)]:
            with self.subTest(key=key), patch.dict(report['unknown']['noReplay'], {key: value}), \
                    self.assertRaises(ValueError):
                packaged.recovery(report, self.source)

    def test_linux_separates_offline_graph_transfer_and_execution(self):
        backends = {name: dict(application=self.app(), passed=True) for name in ('linux', 'ssh')}
        backends['linux']['application']['separateOfflineAuthoring'] = dict(
            publisherAuthenticated=True, artifacts=2, lock=self.digest, wrongLock='dependency-lock-identity-mismatch',
            build='not-run-in-disconnected-container')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr(packaged.SELECTION, '{}')
            for path, kind in packaged.RECEIPTS['linux'].items():
                record = dict(schemaVersion=f'latent.dev.packaged-{kind}.v1', sourceCommit=self.source, passed=True)
                if kind == 'devcontainer-probe':
                    record.update(runtimeCompiled=False, sourceCheckoutUsedByApplication=False,
                        absentCompilers=list(range(9)), editorTasksSha256=self.digest,
                        cleanup='owned-remote-node-reaped-workspace-purged-client-state-retained',
                        application=dict(self.app(), down={'reaped': True}, finalDown={'reaped': True}))
                if kind == 'linux-probe':
                    record.update(backends=backends, runtimeCompiled=False, sourceCheckoutUsedByApplication=False,
                                  environment='fresh-ubuntu-24.04-os-container-with-network-none',
                                  absentHostCompilers=list(range(9)))
                archive.writestr(path, json.dumps(record))
        _, result = packaged.unpack(buffer.getvalue(), 'linux', self.source, qualification.LANGUAGES)
        self.assertEqual(result['offlineRustTransfer']['build'], 'not-run-in-disconnected-container')
        self.assertEqual(result['rustBackends']['ssh']['nodeCases'], 1)
        self.assertEqual(result['devcontainer']['editorTasks'], self.digest)
        self.assertTrue(result['devcontainer']['remoteNodeReaped'])
        with self.assertRaises(ValueError):
            packaged.unpack(buffer.getvalue(), 'linux', 'f' * 40, qualification.LANGUAGES)

    def test_partial_or_failed_schedule_cannot_supply_a_clean_host_pass(self):
        run = dict(id=45, run_attempt=1, head_sha=self.source, event='workflow_dispatch',
                   repository=dict(full_name=packaged.actions.REPOSITORY), status='completed', conclusion='failure',
                   path='.github/workflows/developer-packaged-qualification.yml')
        builds = dict(complete=True, checkout=self.source, head=self.source)
        with patch.object(packaged.actions, 'api', side_effect=[json.dumps(run), '{"total_count":0,"artifacts":[]}']), \
                patch.object(packaged.actions, 'completed_job', side_effect=[dict(id=11, conclusion='failure'), None]):
            result = packaged.collect(45, builds)
        self.assertFalse(result['passed'])
        self.assertEqual(result['platforms']['windows']['status'], 'failure')
        self.assertEqual(result['platforms']['linux']['status'], 'not-run')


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

    def test_partial_rerun_uses_the_original_execution_for_carried_success_only(self):
        run = dict(id=42, run_attempt=2, repository={'full_name': qualification.actions.REPOSITORY},
                   path='.github/workflows/developer-tools.yml', event='workflow_dispatch',
                   head_sha=self.commit, conclusion='success')
        original = dict(id=10, run_id=42, head_sha=self.commit, run_attempt=1, runner_id=51,
                        name='Guest tool bundle and maintained application builds (go)',
                        status='completed', conclusion='success', started_at='2026-12-14T01:02:03Z',
                        completed_at='2026-12-14T01:03:04Z')
        latest = dict(original, id=22, run_attempt=2)

        def result(*jobs):
            with patch.object(qualification.actions, 'api', side_effect=[
                    json.dumps(run), json.dumps({'total_count': len(jobs), 'jobs': jobs}),
                    json.dumps({'total_count': 0, 'artifacts': []})]), \
                    patch.object(qualification, 'inspect', return_value={'status': 'passed'}) as inspect:
                row = qualification.collect(42, self.commit)['languages']['go']
                if row['status'] == 'passed':
                    self.assertEqual(inspect.call_args.args[2]['id'], row['job'])
                else:
                    inspect.assert_not_called()
                return row

        self.assertEqual(result(latest, original), dict(status='passed', job=10, attempt=1,
                                                       carriedForward={'job': 22, 'attempt': 2}))
        for key, value in [('runner_id', 52), ('started_at', '2026-12-14T02:00:00Z'),
                           ('completed_at', '2026-12-14T02:10:00Z'), ('conclusion', 'failure')]:
            with self.subTest(key=key):
                self.assertEqual(result({**original, key: value}, latest), dict(status='passed', job=22, attempt=2))
        self.assertEqual(result(original), {'status': 'not-run'})
        self.assertEqual(result(original, dict(latest, conclusion='failure'))['status'], 'failure')
        with self.assertRaisesRegex(ValueError, 'ambiguous developer job'):
            result(original, dict(original, id=11), latest)

    def test_failed_or_missing_language_cannot_complete(self):
        run = {'id': 42, 'repository': {'full_name': qualification.actions.REPOSITORY},
               'path': '.github/workflows/developer-tools.yml', 'event': 'pull_request',
               'head_sha': self.commit, 'run_attempt': 2, 'conclusion': 'failure'}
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
