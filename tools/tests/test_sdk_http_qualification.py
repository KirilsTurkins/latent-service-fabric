import json
from unittest import TestCase
from unittest.mock import patch

from tools import sdk_http_qualification as http
from tools import sdk_http_cases as cases
from tools import sdk_managed_runtime as runtime

HEAD = 'a' * 40
CHECKOUT = 'b' * 40
COMPONENT = {'sha256': 'sha256:' + '3' * 64, 'bytes': 65536}


def workflow(**fields):
    return json.dumps(dict({'id': 42, 'head_sha': HEAD, 'event': 'pull_request',
        'repository': {'full_name': http.actions.REPOSITORY}, 'status': 'completed', 'conclusion': 'success',
        'run_attempt': 2, 'html_url': 'https://example.invalid', 'path': '.github/workflows/go-guest.yml'},
        **fields)).encode()


def peer(committed=False):
    kinds = ['connection-accepted', 'request-started', 'request-complete',
             'mutation-committed' if committed else 'response-write-complete', 'peer-connection-closed']
    return dict(schemaVersion='latent.standard-http.conformance.v1', state='stopped', failure=None,
                openConnections=0, listeningOrigins=0, connectionBoundRejections=0, rejectedRequests=0,
                startedRequests=1, acceptedConnections=1, completedResponseWrites=int(not committed),
                committedMutations=int(committed), events=[dict(sequence=i, request=1, kind=kind)
                                                         for i, kind in enumerate(kinds, 1)],
                requests=[dict(request=1, state='closed', method='POST' if committed else 'GET',
                               vector='commit-close' if committed else 'domain-json',
                               closeReason='response-withheld-after-commit' if committed else 'response-write-complete')])


class HttpReportTests(TestCase):
    def test_c_workers_share_native_products_and_require_fresh_calls(self):
        from tools.c_guest.threading import IMPORTS, PROFILE
        from tools.c_thread_runtime_fixture import LIMITS
        native = dict.fromkeys(range(5), COMPONENT)
        calls = []
        for index, label in enumerate(['authority-0', 'authority-1', *runtime.C_WORKERS]):
            key = 'c-thread-' + label
            fault = index < 2 or label in ('root-trap', 'callback-trap', 'cancel', 'deadline')
            row = dict(activation=key, exitCode=4 if fault else 3 if label == 'application-error' else 0,
                       retirement=dict(activation=key, physicalOwnersAfter=0, activeProviderCountersAfter=0))
            if index < 2:
                row['missingCapability'] = IMPORTS[index]
            calls.append(row)
        workers = dict(native=native, component=COMPONENT, source=COMPONENT['sha256'], profile=PROFILE,
                       limits=LIMITS, cleanShutdown=True, calls=calls)
        result = dict(clients=[dict(node=dict(native=native)) for _ in range(2)], threadRuntime=workers)
        self.assertEqual(len(runtime.c_workers(result)['calls']), 20)
        for record, change in ((workers, dict(native={})), (workers, dict(calls=calls[:-1])),
                               (calls[-1]['retirement'], dict(physicalOwnersAfter=1))):
            with patch.dict(record, change), self.assertRaises(ValueError):
                runtime.c_workers(result)

    def test_published_dotnet_tasks_require_matching_release_and_idle_cells(self):
        release = COMPONENT['sha256']
        qualification = dict(schemaVersion='latent.dotnet.published-tasks.qualification.v1', status='passed',
                             source={'head': CHECKOUT}, component=COMPONENT, workflow=COMPONENT,
                             profile='dotnet-stackful-task-wait-v1', invocations=4,
                             httpAuthorityAdded=False, applicationSchedulerReplacement=False)
        capacity = dict(observationAvailable=True, active=0, queueDepth=0, quarantined=0)
        revision = dict(releaseDigest=release)
        data = dict(resolvedRevision=revision, consumption=dict(cpuFuel='5', peakMemoryBytes='64', wallTimeMicros='2'))
        rows = []
        for mode in ('legacy', 'modern', 'error', 'cancel'):
            call = dict(processReaped=True, activation=mode, exitCode=0, response=dict(category='success', data=data))
            retired = dict(phase=mode + '-retired', inventory=dict(queueDepth='0', cellCapacity=[capacity]))
            rows.append(dict(mode=mode, invocation=call, retirement=retired))
        denied = dict(exitCode=4, response={'outcomeKnown': True}, processReaped=True)
        node = dict(status='passed', nodeShutdown=dict(reaped=True, record={'clean': True}),
                    dotnetTaskRuntimeAuthority={'denied': denied}, dotnetPublishedTasks=dict(status='passed', cases=rows),
                    invocations=[row['invocation'] for row in rows])

        def observe():
            with patch.object(http.actions, 'Reports') as reader:
                reader.read.side_effect = [qualification, node]
                result = runtime.dotnet_tasks(reader, CHECKOUT, 'dotnet-published-tasks')
                reader.read.assert_called_with('dotnet-published-tasks/node/workflow.json', release)
                return result

        self.assertEqual(len(observe()['calls']), 4)
        for record, change in ((capacity, dict(active=1)), (capacity, dict(quarantined=1)),
                               (denied, dict(exitCode=0)), (revision, dict(releaseDigest=HEAD)),
                               (node['nodeShutdown'], dict(reaped=False))):
            with patch.dict(record, change), self.assertRaises(ValueError):
                observe()

    def test_java_workers_require_matching_signed_logs_and_all_iterations(self):
        builds, logs = {}, {}
        for index, (folder, (fixture, case)) in enumerate(runtime.JAVA_WORKERS.items()):
            profile = ('teavm-activation-fibers-io-v1' if fixture in ('fiber-io', 'worker-libraries')
                       else 'teavm-activation-fibers-v1')
            builds[f'java-{folder}/FIBERS-COMPILE.json'] = dict(
                profile=profile, fixture=fixture, sourceDigest=COMPONENT['sha256'],
                componentDigest='sha256:' + str(index) * 64, status='component-built-unqualified',
                nodeExecution='not-run')
            rows = [f'{profile} iteration={i} mode={j} consumption=BudgetConsumption '
                    '{ cpu_fuel: 10, peak_memory_bytes: 20, wall_time_micros: 30, ... }'
                    for i in range(3) for j in range(4)]
            logs[f'java-{folder}/signed-runtime.log'] = '\n'.join([
                *rows, f'test runtime::signed_java_{case} ... ok',
                'test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 8 filtered out;']).encode()
        with patch.object(http.actions, 'Reports') as reader:
            reader.read.side_effect = builds.__getitem__
            reader.read_bytes.side_effect = logs.__getitem__
            report = runtime.java_workers(reader)
            self.assertEqual(len(report['timers']['calls']), 12)
            key = 'java-standard-timers/signed-runtime.log'
            original = logs[key]
            for other in (original.replace(b'iteration=2', b'iteration=1'), original.split(b'\n', 1)[1],
                          logs['java-activation-fibers/signed-runtime.log'], original.replace(b'1 passed', b'0 passed')):
                logs[key] = other
                with self.assertRaises(ValueError):
                    runtime.java_workers(reader)

    def test_signed_go_runtime_keeps_calls_and_admission_observations_distinct(self):
        primary = 'go-component-activation-v5'
        control = 'go-component-activation-v1'

        def material(profile, letter):
            return dict(profile=profile, componentDigest='sha256:' + letter * 64,
                        sourceDigest=COMPONENT['sha256'], bindingDigest=COMPONENT['sha256'])

        reports = {}
        for name, (case, calls, fields, outcomes) in runtime.go_programmes().items():
            inputs = {primary: material(primary, 'a')}
            if name == 'synchronization':
                inputs[control] = material(control, 'b')
            reports[f'go-{name}-result/receipt.json'] = dict(
                schemaVersion=f'lsf.go-{name}-reference.v1', sourceRevision=CHECKOUT, case=case,
                sourceBefore={'input': HEAD}, sourceAfter={'input': HEAD}, compilerInputsBefore=inputs,
                compilerInputsAfter=inputs, signedInvocations=calls, nodeQueueCeiling=8,
                signedCases=[dict(zip(fields, row, strict=True)) for row in outcomes],
                tenantsShareManagerBackendAndCell=True, physicalCells=1, admissionRefusals=2,
                foreignCancellationControls=2, observedMaximumQueued=7, timerCeiling=2)
        measured = runtime.go_runtime(reports.__getitem__, CHECKOUT)
        self.assertEqual(sum(row['invocations'] for row in measured.values()), 104)
        self.assertEqual(len(measured['queued']['observations']), 34)
        queue = reports['go-queued-result/receipt.json']
        altered = {primary: material(primary, 'c')}
        for change in (dict(sourceRevision=HEAD), dict(physicalCells=2), dict(signedInvocations=34),
                       dict(compilerInputsBefore=altered, compilerInputsAfter=altered),
                       dict(signedCases=queue['signedCases'][:-1])):
            with self.assertRaises(ValueError):
                runtime.go_runtime(lambda key: dict(queue, **change) if key.startswith('go-queued-')
                                 else reports[key], CHECKOUT)
        sync = reports['go-synchronization-result/receipt.json']
        sync['compilerInputsBefore'][control] = material(control, 'a')
        with self.assertRaises(ValueError):
            runtime.go_runtime(reports.__getitem__, CHECKOUT)

    def test_scheduler_uses_same_node_and_needs_fresh_calls_after_refusals(self):
        terminal = ('opaque-promise', 'callback-throw', 'unhandled-rejection', 'root-rejection')
        outcomes = [(name, 'guest-trap') for name in terminal] + [('live-interval', 'deadline-exceeded')]
        profiles = ['task', 'queue', 'native', 'timer', 'memory']
        fixture = {'status': 'passed', 'schemaVersion': 'latent.typescript.signed-scheduler.v1',
                   'profile': 'current', 'native': {'node': COMPONENT},
                   'compiler': dict.fromkeys(('engine', 'engineReceipt', 'splicer', 'splicerReceipt'), COMPONENT),
                   'programmes': {key: dict(component=COMPONENT, report=COMPONENT, calls=count,
                                             source=COMPONENT['sha256'])
                                  for key, count in (('limits', 15), ('lifecycle', 24))}}
        limits = dict(status='passed', artifact=dict(component=COMPONENT),
                      cases=[dict(profile=name, phase=phase) for name in profiles
                             for phase in ('bootstrap', 'boundary', 'fresh')],
                      profiles=[dict(name=name, boundary=dict(admitted=8)) for name in profiles])
        limits['profiles'][-1]['boundary'] = dict(terminal='guest-trap', memoryBudget=128,
                                                 bootstrapPeak=2, negativePeak=100)
        lifecycle = dict(status='passed', artifact=dict(component=COMPONENT),
                         cases=[dict(name=name, outcome=dict(terminal=code))
                                for name, code in outcomes + [('fresh', None)] * 19])
        reports = {'scheduler/qualification.json': fixture, 'scheduler/lifecycle/node/qualification.json': lifecycle,
                   'scheduler/limits/node/qualification.json': limits}
        fetch = dict(nativeTuple=fixture['native'], runtimeProfile='current')
        self.assertEqual(cases.scheduler(reports.get, fetch)['limits']['admitted']['timer'], 8)
        with self.assertRaisesRegex(ValueError, 'different scheduler products'):
            cases.scheduler(reports.get, dict(fetch, nativeTuple={}))
        limits['cases'][-1]['phase'] = 'bootstrap'
        with self.assertRaisesRegex(ValueError, 'scheduler recovery missing'):
            cases.scheduler(reports.get, fetch)

    def test_lost_reply_is_one_commit_without_a_completed_response(self):
        source = peer(True)
        row = cases.peer_counts(source, 1)
        self.assertEqual(row['withheldResponseRequests'], [1])
        self.assertEqual(row['completedWrites'], 0)
        with self.assertRaises(ValueError):
            cases.peer_counts(source, 0)
        for obj, change in [(source, dict(committedMutations=2)), (source, dict(openConnections=1)),
                            (source['requests'][0], dict(method='GET')),
                            (source['events'][3], dict(kind='response-write-complete'))]:
            with patch.dict(obj, change), self.assertRaises(ValueError):
                cases.peer_counts(source, 1)

    def test_go_second_build_retains_first_host_and_links_every_call(self):
        built = dict(COMPONENT, sha256='sha256:' + '4' * 64)
        main = 'tools/fixtures/go-http-adversarial/main.go'
        standard = {'status': 'passed', 'suite': 'standard', 'cases': [str(n) for n in range(33)],
                    'sources': {'peer': COMPONENT}, 'binaries': {'latentd': COMPONENT}, 'peer': peer(),
                    'artifact': {'component.wasm': COMPONENT, 'bindings.json': COMPONENT}}
        calls = [{'name': str(n), 'revision': {'releaseDigest': built['sha256']}} for n in range(9)]
        adversarial = dict(standard, suite='adversarial', cases=[c['name'] for c in calls],
                           adversarialCases=calls, sources={**standard['sources'], main: built},
                           artifact={'component.wasm': built, 'bindings.json': COMPONENT,
                                     'source-inputs.json': built, 'build-observation.json': COMPONENT})
        build = {'packageAssembled': True, 'sourceDigest': built['sha256'], 'componentDigest': built['sha256'],
                 'observationDigest': COMPONENT['sha256']}
        def read(name, expected=None):
            if name.startswith('go-standard'):
                self.assertEqual(expected, COMPONENT['sha256'])
                return {'status': 'passed', 'schemaVersion': 'latent.go.standard-http.build-qualification.v1',
                        'node': standard}
            if name.startswith('go-http-adversarial'):
                return {'status': 'passed', 'schemaVersion': 'latent.go.http-adversarial.qualification.v1',
                        'componentCompilationPerformed': True, 'nativeCompilationPerformed': False,
                        'build': build, 'node': adversarial, 'materials': {main: built},
                        'precedingQualification': COMPONENT}
            return {'status': 'passed', 'schemaVersion': 'latent.go.http-libraries.qualification.v1',
                    'variants': [{'component': COMPONENT, 'node': dict(standard, suite='libraries')}] * 2}
        self.assertEqual(cases.go(read, CHECKOUT)['adversarial']['component'], built)
        for obj, key, wrong in ((calls[3]['revision'], 'releaseDigest', COMPONENT['sha256']),
                                (build, 'componentDigest', COMPONENT['sha256']),
                                (adversarial, 'binaries', {'latentd': built}),
                                (adversarial['sources'], main, COMPONENT)):
            with patch.dict(obj, {key: wrong}), self.assertRaisesRegex(ValueError, 'drift'):
                cases.go(read, CHECKOUT)

    def test_worker_stop_needs_shutdown_and_physical_peer_closure_even_when_rpc_is_lost(self):
        from tools.go_node_stop_probe import ZERO_FIELDS, interrupted, shutdown
        primary = dict(releaseDigest=COMPONENT['sha256'], publicationId='original')
        report = dict.fromkeys(ZERO_FIELDS, 0)
        report.update(clean=True, epochHelperJoined=True, telemetryFlushed=True)
        node = dict(reaped=True, record=dict(event='stopped', clean=True, report=report))
        call = dict(processReaped=True, activation='rust-thread-http-stop', exitCode=5, decoded=None,
                    response=dict(outcomeKnown=False, error=dict(code='rpc-failed')))
        requests = [dict(vector=vector, closeReason='closed') for vector in ('partial-body', 'pending-headers')]
        peer = dict(requests=requests, openConnections=0)
        original = dict(status='passed', selectedRevision=primary, nodeShutdown=node, invocation=call,
                        activation=call['activation'], peer=peer, pending=dict(peer=dict(requests=requests)))
        summary = dict(selectedRevision=primary, terminal=interrupted(call), shutdown=shutdown(node),
                       observation=COMPONENT)

        def read(path, digest):
            self.assertEqual((path, digest), ('node/rust-thread-http-live-stop.json', COMPONENT['sha256']))
            return original

        result = cases.worker_shutdown(summary, primary, read)
        self.assertIs(result['liveStop']['terminal']['outcomeKnown'], False)
        for record, change in [(report, dict(liveStores=1)), (node, dict(reaped=False)),
                               (requests[0], dict(closeReason='peer-request-deadline')),
                               (peer, dict(openConnections=1)), (call, dict(exitCode=0))]:
            with patch.dict(record, change), self.assertRaises(ValueError):
                cases.worker_shutdown(summary, primary, read)

    def test_interrupted_workers_need_physical_retirement_and_the_original_failure(self):
        from copy import deepcopy
        revision = dict(releaseDigest=COMPONENT['sha256'], publicationId='original', routeGeneration='6')
        witness = dict(acceptedPeerRequests=18, foreignPeerRequests=8, component=COMPONENT)
        for name in ('witness', 'cancel', 'drain', 'deadline', 'fresh'):
            code = {'cancel': 'cancelled', 'deadline': 'deadline-exceeded'}.get(name)
            data = dict(resolvedRevision=revision, consumption=dict(outboundRequests=2 if name == 'cancel' else 4))
            response = dict(outcomeKnown=True, data=data)
            costs = dict(reusableStores=1, lifecycleRoots=dict(retired=1),
                         guardedStacks=dict(mappings=3, unmaps=3, mappedBytes=600, unmappedBytes=600))
            row = witness[name] = dict(status='passed', selectedRevision=revision, runtimeCost=costs,
                                      unjoinedAtReturn=name in ('cancel', 'deadline', 'drain'),
                                      invocation=dict(response=response, processReaped=True, exitCode=4 if code else 0,
                                                      decoded=None if code else [{'ok': 'value'}]))
            if code:
                row['interruption'] = dict(kind=name, headersReleased=False, bodyReleased=name == 'deadline',
                                           cancellation='accepted' if name == 'cancel' else None)
                response['error'] = dict(code=code)
                data['terminalState'] = code.replace('-', '_')
        witness['foreignRecovery'] = {key: deepcopy(witness['fresh']) for key in ('cancel', 'deadline')}
        first = witness['witness']
        first['selectedRevision'] = dict(revision, routeGeneration='4')
        first['invocation']['response']['data']['resolvedRevision'] = first['selectedRevision']
        for row in witness['foreignRecovery'].values():
            row['selectedRevision']['publicationId'] = 'other'
        self.assertEqual(len(cases.worker_retirement(witness)['runtimeCosts']), 7)
        for record, change in [(revision, dict(publicationId='other')),
                               (revision, dict(routeGeneration='5')),
                               (first['selectedRevision'], dict(routeGeneration='6')),
                               (witness['deadline']['interruption'], dict(headersReleased=True)),
                               (witness['cancel']['invocation'], dict(decoded=[{'ok': 'queued'}])),
                               (costs['guardedStacks'], dict(unmaps=2))]:
            with patch.dict(record, change), self.assertRaises(ValueError):
                cases.worker_retirement(witness)

    def test_partial_runs_remain_distinct(self):
        for run, conclusion, expected in (
                (workflow(status='in_progress'), None, 'in-progress'),
                (workflow(conclusion='failure'), 'failure', 'workflow-failed'),
                (workflow(), 'skipped', 'not-run'),
                (workflow(), 'success', 'report-not-produced')):
            job = {'id': 7, 'html_url': 'https://example.invalid', 'conclusion': conclusion, 'steps': []}
            with self.subTest(expected=expected), patch.object(http.actions, 'api', return_value=run), \
                    patch.object(http.actions, 'completed_job', return_value=job):
                result = http.collect(HEAD, CHECKOUT, [42])
                self.assertFalse(result['complete'])
                self.assertEqual(result['languages']['go']['status'], expected)
                self.assertEqual(result['languages']['rust']['status'], 'not-run')

    def test_wrong_head_dispatch_checkout_and_duplicate_owner(self):
        for run, ids in ((workflow(head_sha=CHECKOUT), [42]), (workflow(event='workflow_dispatch'), [42]),
                         (workflow(), [42, 42])):
            with patch.object(http.actions, 'api', return_value=run), self.assertRaises(ValueError):
                http.collect(HEAD, CHECKOUT, ids)

    def test_c_pair_must_share_checkout_and_runtime(self):
        clients = []
        for name, tail in [('libfetch', ['early-close', 'sibling']), ('libucl', ['file', 'glob'])]:
            clients.append({'client': name, 'runtimeInputsDigest': COMPONENT['sha256'],
                'node': {'status': 'passed', 'client': name, 'component': COMPONENT, 'peerShutdown': peer(),
                         'cases': [{'case': case} for case in ['normal', 'not-found', 'denied', *tail]]}})
        result = {'schemaVersion': 'latent.c.http-pair.qualification.v1', 'status': 'passed',
                  'source': {'head': CHECKOUT, 'tree': HEAD}, 'independentClientCount': 2,
                  'nativeTuple': {'sourceHead': CHECKOUT, 'sourceTree': HEAD}, 'clients': clients}
        self.assertEqual(len(cases.c(lambda _: result, CHECKOUT)), 2)
        with self.assertRaises(ValueError):
            cases.c(lambda _: result, HEAD)
        clients[1]['runtimeInputsDigest'] = 'sha256:' + '4' * 64
        with self.assertRaises(ValueError):
            cases.c(lambda _: result, CHECKOUT)

    def test_two_pools_must_drain_unjoined_worker(self):
        data = {'qualified.json': {'status': 'passed', 'formatVersion': 1, 'signedWitness': COMPONENT,
                'component': COMPONENT, 'clients': [{'package': name, 'archiveSha256': COMPONENT['sha256']}
                                                  for name in ('waki', 'golem-wasi-http')]},
                'node/witness.json': {'status': 'passed', 'actualSignedSiblingProgress': True,
                'component': COMPONENT, 'drain': {'status': 'passed', 'unjoinedAtReturn': True,
                                                 'applicationYieldInserted': False}}}
        self.assertTrue(cases.rust(data.get, CHECKOUT)['worker']['siblingProgress'])
        data['node/witness.json']['drain']['unjoinedAtReturn'] = False
        with self.assertRaises(ValueError):
            cases.rust(data.get, CHECKOUT)
