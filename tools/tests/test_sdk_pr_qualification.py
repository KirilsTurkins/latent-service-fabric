"""One source report must use one PR head and one integration checkout."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import sdk_pr_qualification as sdk


HEAD = 'a' * 40
CHECKOUT = 'b' * 40


def results():
    return {suite: {'languages': {name: {'status': 'passed'} for name in sdk.dependencies.LANGUAGES},
                    'complete': True, 'head': HEAD, 'checkout': CHECKOUT, 'commit': HEAD}
            for suite in ('dependencies', 'sockets', 'http')}


class PullRequestQualification(unittest.TestCase):
    def test_candidate_schedule_is_separate_from_pr_source_and_requires_both_hosts(self):
        source = 'c' * 40
        candidate = dict(head=source, checkout=source, run=12, complete=True, languages={
            name: dict(status='passed', transfer={'bytes': 24}, builds=dict.fromkeys(('initial', 'updated', 'removed')))
            for name in sdk.dependencies.LANGUAGES})
        windows = dict(status='passed', applications={name: dict(nodeCases=4, portableCases=4)
                                                      for name in sdk.dependencies.LANGUAGES})
        installed = dict(run=13, conductor=source, candidateRuns={'runtime': 11}, passed=False,
                         platforms={'windows': windows, 'linux': {'status': 'in-progress'}})
        reports = results()
        summary = sdk.matrix(HEAD, CHECKOUT, reports)
        with patch.object(sdk.dependencies, 'collect', return_value=candidate), \
                patch.object(sdk.packaged, 'collect', return_value=installed) as collect:
            with self.assertRaisesRegex(ValueError, 'direct candidate'):
                sdk.add_candidate(summary, reports, CHECKOUT, 12, 13)
            sdk.add_candidate(summary, reports, source, 12)
            collect.assert_not_called()
            self.assertIn('No installed schedule was selected.', sdk.candidate_table(reports))
            self.assertEqual(summary['packagedInstallation'], 'not-assessed')
            sdk.add_candidate(summary, reports, source, 12, 13)
            collect.assert_called_once_with(13, candidate)
            self.assertEqual(summary['checkout'], CHECKOUT)
            self.assertTrue(summary['sourceSuitesPassed'])
            self.assertFalse(sdk.selected_passed(summary, reports))
            self.assertIn('| go | 3 | 24 | 4 | 4 |', sdk.candidate_table(reports))
            installed['platforms']['linux'] = dict(status='passed', offlineRustTransfer={'artifacts': 2},
                rustBackends={'linux': {'nodeCases': 3}, 'ssh': {'nodeCases': 2}})
            installed['passed'] = True
            sdk.add_candidate(summary, reports, source, 12, 13)
            self.assertFalse(sdk.selected_passed(summary, reports))
            self.assertEqual(summary['packagedInstallation'], 'incomplete')
            windows['recovery'] = {'cases': {'expiry': {'nodeCases': 3, 'code': 'unavailable'}}}
            installed['platforms']['linux']['devcontainer'] = {'nodeCases': 3}
            self.assertFalse(sdk.selected_passed(summary, reports))
            windows['outsideRustProject'] = dict(status='passed', nodeCases=3, artifacts=135)
            sdk.add_candidate(summary, reports, source, 12, 13)
            self.assertTrue(sdk.selected_passed(summary, reports))
            self.assertEqual(summary['packagedInstallation'], 'passed')
            table = '\n'.join(sdk.candidate_table(reports))
            for phrase in ('3 direct Linux and 2 SSH', 'devcontainer ran 3', '135 captured', 'without replay'):
                self.assertIn(phrase, table)

    def test_six_signed_programmes_are_independent_of_http_success(self):
        reports = results()
        self.assertEqual(sdk.runtime_matrix(reports), dict.fromkeys(sdk.dependencies.LANGUAGES, 'not-run'))
        jobs = reports['http']['languages']
        for language in ('c', 'java', 'go'):
            jobs[language][language + 'Runtime'] = {'observed': True}
        jobs['typescript']['observations'] = {'fetch': {'scheduler': {'observed': True}}}
        jobs['dotnet']['dotnetRuntime'] = dict.fromkeys(sdk.http.runtime.DOTNET, {'observed': True})
        reports['rust-runtime'] = {'status': 'passed'}
        summary = dict(sourceSuitesPassed=True, signedRuntime=sdk.runtime_matrix(reports))
        self.assertTrue(sdk.selected_passed(summary, reports, require_runtime=True))
        jobs['dotnet']['dotnetRuntime'].popitem()
        jobs['go']['status'] = 'workflow-failed'
        del jobs['typescript']['observations']['fetch']['scheduler']
        summary['signedRuntime'] = sdk.runtime_matrix(reports)
        self.assertEqual(summary['signedRuntime']['dotnet'], 'not-run')
        self.assertEqual(summary['signedRuntime']['typescript'], 'not-run')
        self.assertEqual(summary['signedRuntime']['go'], 'workflow-failed')
        self.assertFalse(sdk.selected_passed(summary, reports, require_runtime=True))

    def test_signed_nonblocking_companion_keeps_attempts_and_physical_release(self):
        source = sdk.sdk_stream_provider
        rows = [dict(scenario=i, value=value, outboundRequests=int(i != 2), liveConnections=0,
                     hostMemoryBytesAfterCleanup=0) for i, value in enumerate((4, 1, 2))]
        tests = [f'test {name} ... ok' for name in source.TCP]
        def log(entries):
            return '\n'.join([*tests, *['NONBLOCKING_STREAM_CASE ' + json.dumps(row) for row in entries],
                              f'test result: ok. {len(tests)} passed; 0 failed; 0 ignored; 0 measured; '
                              '0 filtered out; finished in 0.1s']).encode()

        self.assertEqual(source.companion(log(rows))['observations'], rows)
        for key in ('liveConnections', 'hostMemoryBytesAfterCleanup', 'outboundRequests'):
            with self.assertRaises(ValueError):
                source.companion(log([*rows[:2], {**rows[2], key: 1}]))
        for entries in (rows[:2], rows + rows[:1]):
            with self.assertRaises(ValueError):
                source.companion(log(entries))
        tests.pop()
        with self.assertRaises(ValueError):
            source.companion(log(rows))

    def test_signed_node_coverage_is_separate_from_host_tls(self):
        src = sdk.sdk_stream_provider

        def log(names):
            return ('\n'.join(f'test {name} ... ok' for name in names) +
                    f'\ntest result: ok. {len(names)} passed; 0 failed; 0 ignored; 0 measured; 75 filtered out;').encode()

        names = src.TLS | src.NODE
        self.assertEqual(src.signed_cases(log(names)),
                         {'signedCases': sorted(src.TLS), 'signedNodeCases': sorted(src.NODE)})
        for missing in names:
            with self.assertRaises(ValueError):
                src.signed_cases(log(names - {missing}), require_node=False)
        with self.assertRaises(ValueError):
            src.signed_cases(log(src.TLS))

    def test_provider_reference_requires_original_source_and_all_storage_released(self):
        src = sdk.sdk_stream_provider
        signed = ('\n'.join(f'test {case} ... ok' for case in src.TLS) +
                  '\ntest result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 75 filtered out;').encode()
        group = {'peakBytes': 80, 'remainingBytes': 0, 'allowanceBytes': 100}
        profiles = {case: {'case': 'case', 'transport': group, 'trustConfiguration': group, 'traceSha256': HEAD}
                    for case in ('maximum', 'exchange', 'denied', 'abort', 'reuse', 'plaintext')}
        record = {'schemaVersion': 'lsf.host-tls-provider-reference.v1', 'sourceRevision': CHECKOUT,
                  'testExitCode': 0, 'ignored': [], 'productionInstallation': False, 'accountingQualified': False,
                  'sourceBefore': {'selectedProvider': {'package': {}}}, 'cases': ['case'],
                  'allocationProfiles': profiles, 'compiler': 'rustc', 'testExecutableSha256': HEAD,
                  'compiledTls': {}, 'testThreadStackResidency': {}, 'establishedSocketBuffers': {}}
        record['sourceAfter'] = record['sourceBefore']
        with patch.object(src.provider, 'outcomes', return_value=['case']):
            self.assertEqual(set(src.host(record, b'', signed, CHECKOUT)['signedCases']), src.TLS)
            samples = [f'TLS_{prefix}STACK tls12={tls} phase={phase} mapping=2097152 rss={rss}'
                       for tls in ('false', 'true') for phase in ('before', 'established', 'retired')
                       for prefix, rss in (('', 8192), ('PEER_', 4096))]
            samples.append('test tests::tls::current_maximum_valid_chain_roots_and_stapled_extension_retire_actual_owners ... ok')
            samples.extend(f'TLS_SOCKET_BUFFERS tls12={tls} send=32768 receive=65536 allowance=98304'
                           for tls in ('false', 'true'))
            log = '\n'.join(samples).encode()
            measured = dict(record, peerThreadStackResidency=src.provider.worker_stack_residency(log, peer=True),
                            testThreadStackResidency=src.provider.worker_stack_residency(log),
                            establishedSocketBuffers=src.provider.established_socket_buffers(log))
            report = src.host(measured, b'', signed, CHECKOUT, log)
            lines = src.markdown({src.HOST: dict(report, status='passed', run=1, job=2)})
            self.assertIn('| TLS 1.3 | Peer | 2,097,152 | 4,096 | 4,096 | 4,096 |', lines)
            for invalid in (None, log.replace(b'rss=4096', b'rss=8192'), log.replace(b'send=32768', b'send=1')):
                with self.assertRaises(ValueError):
                    src.host(measured, b'', signed, CHECKOUT, invalid)
            for change in ({'ignored': ['case']}, {'sourceAfter': {}}, {'sourceRevision': HEAD}):
                with self.assertRaises(ValueError):
                    src.host({**record, **change}, b'', signed, CHECKOUT)
            group['remainingBytes'] = 1
            with self.assertRaises(ValueError):
                src.host(record, b'', signed, CHECKOUT)

    def test_linux_provider_observations_keep_resolver_retirement_separate(self):
        boot = sdk.sdk_linux_streams
        rows = []
        for case in boot.CASES:
            row = dict.fromkeys(boot.FIELDS, 1)
            row.update(case=case, priorDnsFrees=int(case in boot.NAMED))
            if case == 'provider-named-address-denied':
                row.update(rootsPeakBytes=0, tlsPeakBytes=0)
            rows.append(row)

        def encode(selected):
            return b'\n'.join(b'2026-12-13T09:00:00Z ' + json.dumps(row).encode() for row in selected)

        results = boot.samples(encode(rows))
        self.assertEqual(len(results), 21)
        rounds = [dict(reuseRound=i, ownerGeneration=i + 9, pendingBytes=4096, finalFrees=i + 2)
                  for i in range(4)]
        last = dict.fromkeys(boot.FIELDS, 0)
        last.update(case=boot.REUSE, stackResidentBytes=4096, pendingBytes=4096, finalFrees=5)
        measured = boot.samples(encode(rows + rounds + [last]))
        self.assertEqual(measured[boot.REUSE]['generations'], rounds)
        broker = dict(brokerBaselineBytes=4096, chargedBytes=131072, pendingBytes=8192, finalFrees=8)
        observed = boot.samples(encode(rows + rounds + [last, broker]))
        self.assertEqual(observed[boot.BROKER], broker)
        cancelled = dict(cancelledBaselineBytes=4096, chargedBytes=131072, pendingBytes=8192, finalFrees=7)
        pair = boot.samples(encode(rows + rounds + [last, cancelled, broker]))
        self.assertEqual(pair[boot.CANCELLED], cancelled)
        encrypted = [dict({boot.BASELINES[key]: 4200}, chargedBytes=393216, pendingBytes=9216, finalFrees=18)
                     for key in (boot.TLS_CANCELLED, boot.TLS_BROKER)]
        plain = rows + rounds + [last, cancelled, broker]
        both = boot.samples(encode(plain + encrypted))
        lines = boot.markdown(dict(samples=both, status='passed', run=1, job=2))
        self.assertIn('| Fresh tenant | 4,200 | 393,216 | 9,216 | 18 |', lines)
        for bad in (encrypted[:1], encrypted[1:], encrypted[::-1],
                    [encrypted[0], dict(encrypted[1], chargedBytes=98304)]):
            with self.assertRaises(ValueError):
                boot.samples(encode(plain + bad))
        for bad in ([cancelled], [broker, cancelled], [cancelled, cancelled, broker]):
            with self.assertRaises(ValueError):
                boot.samples(encode(rows + rounds + [last] + bad))
        report = dict(samples=observed, status='passed', run=1, job=2)
        self.assertIn('131,072 bytes while connected', '\n'.join(boot.markdown(report)))
        for bad in ([broker], rounds + [last, broker, broker], rounds + [last, dict(broker, pendingBytes=0)],
                    rounds + [last, dict(broker, chargedBytes=65536)], rounds + [last, dict(broker, finalFrees=False)]):
            with self.assertRaises(ValueError):
                boot.samples(encode(rows + bad))
        self.assertIn('| 4 | 12 | 4,096 | 5 |', boot.markdown(dict(samples=measured, status='passed', run=1, job=2)))
        for bad in (rounds, [last], rounds[1:] + [last], rounds + [dict(last, finalFrees=4)],
                    rounds[:3] + [dict(rounds[-1], ownerGeneration=11), last],
                    [dict(rounds[0], pendingBytes=0)] + rounds[1:] + [last]):
            with self.assertRaises(ValueError):
                boot.samples(encode(rows + bad))
        self.assertIn('provider-named-tls13', '\n'.join(boot.markdown({'samples': results, 'status': 'passed',
                                                                        'run': 1, 'job': 2})))
        for bad in (rows[1:], rows + rows[:1], rows[:-1] + [dict(rows[-1], tlsPeakBytes=1)],
                    rows[:-2] + [dict(rows[-2], priorDnsFrees=0), rows[-1]]):
            with self.assertRaises(ValueError):
                boot.samples(encode(bad))

    def test_supplemental_runtime_uses_head_and_integration_artifact_name(self):
        run = {'path': '.github/workflows/rust-thread-runtime.yml', 'event': 'pull_request',
               'id': 42, 'head_sha': HEAD, 'repository': {'full_name': sdk.sockets.REPOSITORY}}
        selected = self.discover([run])
        report = {'url': 'https://example.org/run', 'status': 'in-progress'}
        with patch.object(sdk, 'discover', return_value=selected), \
                patch.object(sdk.sdk_rust_runtime, 'collect', return_value=report) as collect:
            summary, reports = sdk.collect(HEAD, CHECKOUT)
        collect.assert_called_once_with(42, HEAD, CHECKOUT)
        self.assertEqual(summary['rustThreadRuntime'], 'in-progress')
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / 'sdk'
            sdk.save(directory, summary, reports)
            self.assertEqual(json.loads((directory / 'rust-runtime.json').read_bytes()), report)
            self.assertIn('Workflow status in-progress', (directory / 'README.md').read_text(encoding='utf-8'))

    def test_detached_flush_must_fail_visibly_before_foreign_reuse(self):
        names = ['flush-baseline', 'flush-interrupted', 'foreign-after-flush',
                 'foreign-flush-interrupted', 'original-after-flush']
        root = {'nativeTimedWaitReference': {'bufferedOutput': {
            'flush-ok': 'flushed=8', 'flush-error': 'observed flush panic'}}, 'polling': {'bufferedOutput': names}}
        calls = [{'activation': key, 'tenant': 'foreign' if key.startswith('foreign-') else 'examples',
                  'argument': 'flush-error' if 'interrupted' in key else 'flush-ok',
                  'typedResult': None if 'interrupted' in key else [{'ok': 'flush pending'}],
                  'physicalRetirementObserved': True, 'cost': {'lifecycleRoots': {'retired': 1}}} for key in names]
        def read(path):
            return {'exitCode': 4, 'response': {'data': {'terminalState': 'guest_trap'},
                    'error': {'code': 'guest-trap'}}} if 'interrupted' in path else {'exitCode': 0}
        check = sdk.sdk_rust_runtime.buffered_output
        self.assertEqual(check(read, root, calls), names)
        with self.assertRaisesRegex(ValueError, 'failure lost'):
            check(lambda _: {'exitCode': 0}, root, calls)
        with self.assertRaisesRegex(ValueError, 'sequence'):
            check(read, root, calls[:-1])
        calls[-1]['physicalRetirementObserved'] = False
        with self.assertRaisesRegex(ValueError, 'not retired'):
            check(read, root, calls)

    def test_worker_comparison_rejects_leaked_stacks_or_busy_baseline(self):
        runtime = sdk.sdk_rust_runtime
        def call(name, count):
            peaks = dict.fromkeys(runtime.KINDS, 0)
            peaks.update(native_owners=1, executors=count)
            return {'activation': name, 'physicalRetirementObserved': True, 'cost': {
                'reusableStores': 1, 'lifecycleRoots': {'retired': 1}, 'peakSums': peaks,
                'refusedRoots': dict.fromkeys(runtime.KINDS, 0),
                'guardedStacks': {'mappings': 1, 'unmaps': 1, 'mappedBytes': 100, 'unmappedBytes': 100}}}
        calls = [call('pools-cold', 2), call('pools-hot', 2), call('after-error', 0)]
        self.assertEqual(runtime.compare(calls)['noWorkers'], calls[2]['cost'])
        with self.assertRaisesRegex(ValueError, 'baseline'):
            runtime.compare(calls[:2] + [call('after-error', 1)])
        calls[0]['cost']['guardedStacks']['unmaps'] = 0
        with self.assertRaisesRegex(ValueError, 'retirement'):
            runtime.compare(calls)

    def discover(self, rows):
        response = json.dumps({'total_count': len(rows), 'workflow_runs': rows})
        with patch.object(sdk.sockets, 'api', return_value=response):
            return sdk.discover(HEAD)

    def test_select_known_pull_request_workflows_once(self):
        run = {'path': '.github/workflows/developer-tools.yml', 'event': 'pull_request',
               'id': 42, 'head_sha': HEAD, 'repository': {'full_name': sdk.sockets.REPOSITORY}}
        self.assertEqual(self.discover([run, dict(run, path='.github/workflows/unrelated.yml')]),
                         {'developer-tools': 42})
        for altered in (dict(run, id=43), dict(run, event='push'), dict(run, head_sha=CHECKOUT),
                        dict(run, repository={'full_name': 'another/repo'})):
            with self.assertRaises(ValueError):
                self.discover([altered, run])

    def test_no_runs_leave_a_readable_table_without_dead_links(self):
        with patch.object(sdk, 'discover', return_value={}):
            summary, reports = sdk.collect(HEAD, CHECKOUT)
        self.assertFalse(summary['sourceSuitesPassed'])
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / 'sdk'
            sdk.save(directory, summary, reports)
            table = (directory / 'README.md').read_text(encoding='utf-8')
            source, runtimes = table.split('## Signed runtime campaigns')
            self.assertEqual(source.count('not-run'), 18)
            self.assertEqual(runtimes.count('not-run'), 6)
            self.assertNotIn('.json)', table)
            self.assertEqual(json.loads((directory / 'summary.json').read_text()), summary)

    def test_tables_keep_unreported_peaks_distinct_from_zero_and_skip_pending_jobs(self):
        image = 'sha256:' + '7' * 64
        record = {'component': image, 'fresh': {'elapsedMicros': 2000, 'componentBytes': 4096},
                  'reused': {'elapsedMicros': 100}, 'runtime': {
                      'deployMicros': 5000, 'firstClientMicros': 12000, 'warmClientMicros': 250}}
        builds = dict.fromkeys(('initial', 'updated', 'removed'), record)
        builds['updated'] = dict(record, runtime=dict(record['runtime'], warmConsumption={'peakMemoryBytes': 0}))
        dep = {'run': 3, 'languages': {'rust': {'job': 4, 'status': 'passed', 'builds': builds},
                                       'java': {'status': 'in-progress'}}}
        worker = {'component': {'sha256': image, 'bytes': 4096}, 'runtimeCosts': {'a': {}, 'b': {}}}
        http = {'languages': {'rust': {'status': 'passed', 'jobUrl': 'https://example.invalid',
                                       'observations': {'worker': worker}}}}
        text = '\n'.join(sdk.source_tables({'dependencies': dep, 'http': http}))
        self.assertEqual(text.count('unreported'), 2)
        self.assertEqual(text.count('/actions/runs/3/job/4'), 3)
        record['resolution'] = dict(lock=image, lockBytes=127, nativeLockMicros=2120,
                                    resolveMicros=2090, reviewMicros=5120, offlineMicros=790)
        table = '\n'.join(sdk.source_tables({'dependencies': dep}))
        self.assertIn('127 | 2.12 | 2.09 | 5.12 | 0.79 |', table)
        self.assertIn('12.00 | 0.25 | 0 |', text)
        self.assertIn('2 worker calls', text)
        self.assertNotIn('socket-clients.md', text)
        self.assertNotIn('java', text)

    def test_no_dependency_keeps_the_runtime_and_missing_owner_counts_stay_unknown(self):
        from tools.sdk_runtime_costs import KINDS
        plain = {'warmRssBytes': 100000, 'warmConsumption': {'peakMemoryBytes': 8192, 'cpuFuel': 99}}
        worker = dict(plain, warmOwnership={'peakSums': dict.fromkeys(KINDS, 2),
                                           'nativeMemory': {'reservedPeakSumBytes': 8192,
                                                            'confirmedPeakSumBytes': 3072},
                                           'guardedStacks': {'mappedBytes': 4096}})
        builds = {'initial': {'runtime': worker}, 'removed': {'runtime': plain}}
        row = {'builds': builds, 'status': 'passed', 'runtimeProfile': 'a-profile'}
        table = sdk.ownership_table({'languages': {'rust': row, 'c': {'status': 'in-progress'}}})
        self.assertIn('rust | `a-profile` | initial | 99 | 8,192 | 100,000 | 2 |', table[-3])
        self.assertTrue(table[-3].endswith('4,096 | 8,192 | 3,072 |'))
        self.assertEqual(table[-2].count('n/a'), 10)
        self.assertIn('removed', table[-2])
        report = {'languages': {'rust': row}}
        self.assertEqual(sdk.ownership_table(report, first=True), [])
        worker.update(firstRssBytes=200000, firstConsumption={'peakMemoryBytes': 16384, 'cpuFuel': 122},
                      firstOwnership=worker['warmOwnership'])
        cold = sdk.ownership_table(report, first=True)
        self.assertIn('initial | 122 | 16,384 | 200,000 |', cold[-2])

    def test_only_complete_source_workflows_pass(self):
        reports = results()
        result = sdk.matrix(HEAD, CHECKOUT, reports)
        self.assertTrue(result['sourceSuitesPassed'])
        self.assertEqual(result['packagedInstallation'], 'not-assessed')
        self.assertEqual(result['productionProvider'], 'not-assessed')
        for suite, report in reports.items():
            for value in (False, 1, 'true'):
                report['complete'] = value
                self.assertFalse(sdk.matrix(HEAD, CHECKOUT, reports)['sourceSuitesPassed'])
            report['complete'] = True
            row = report['languages'].pop('java')
            self.assertEqual(sdk.matrix(HEAD, CHECKOUT, reports)['languages']['java'][suite], 'not-run')
            report['languages']['java'] = {'status': 'in-progress'}
            self.assertFalse(sdk.matrix(HEAD, CHECKOUT, reports)['sourceSuitesPassed'])
            report['languages']['java'] = row

    def test_only_selected_supplemental_jobs_affect_exit_status(self):
        complete = sdk.matrix(HEAD, CHECKOUT, results())
        self.assertTrue(sdk.selected_passed(complete, results()))
        for owner in ('rust-runtime', 'linux-streams', *sdk.sdk_stream_provider.OWNERS):
            for status in ('failure', 'in-progress', 'cancelled', 'not-run', 'passed'):
                reports = {**results(), owner: {'status': status}}
                self.assertEqual(sdk.selected_passed(complete, reports), status == 'passed')
                self.assertFalse(sdk.selected_passed({'sourceSuitesPassed': False}, reports))

    def test_reject_mixed_revisions_and_unknown_languages(self):
        for suite, field in [('sockets', 'commit'), ('http', 'checkout'), ('dependencies', 'head')]:
            reports = results()
            reports[suite][field] = 'c' * 40
            with self.assertRaisesRegex(ValueError, 'mixed'):
                sdk.matrix(HEAD, CHECKOUT, reports)
        reports = results()
        reports['http']['languages']['unknown'] = {'status': 'passed'}
        with self.assertRaisesRegex(ValueError, 'unknown'):
            sdk.matrix(HEAD, CHECKOUT, reports)
