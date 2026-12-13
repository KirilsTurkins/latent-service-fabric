"""Read the language-owned signed HTTP observations without exporting request data."""
import re

from tools.sdk_network_cases import digest, require


def passed(row, schema=None):
    require(row['status'] == 'passed' and (not schema or row['schemaVersion'] == schema),
            'unexpected or unsuccessful HTTP observation')
    return row


def component(identity):
    require(type(identity['bytes']) is int and identity['bytes'] > 0, 'missing component size')
    return {'sha256': digest(identity['sha256']), 'bytes': identity['bytes']}


def peer_counts(peer, uncertain_calls):
    """Keep actual peer activity separate from the caller's observed result."""
    rows = peer['requests']
    require(peer['schemaVersion'] == 'latent.standard-http.conformance.v1'
            and peer['state'] == 'stopped' and peer['failure'] is None
            and 0 < len(rows) <= 256 and len(peer['events']) <= 4096
            and peer['openConnections'] == peer['listeningOrigins'] == 0
            and peer['connectionBoundRejections'] == peer['rejectedRequests'] == 0
            and len(rows) == peer['startedRequests'] == peer['acceptedConnections'],
            'HTTP peer did not settle')
    events = {index: [] for index in range(1, len(rows) + 1)}
    for sequence, event in enumerate(peer['events'], 1):
        require(event['sequence'] == sequence and event['request'] in events, 'HTTP peer event sequence')
        events[event['request']].append(event['kind'])
    writes = commits = redirects = targets = 0
    committed_ids = []
    for index, row in enumerate(rows, 1):
        kinds = events[index]
        require(row['request'] == index and row['state'] == 'closed'
                and kinds[:3] == ['connection-accepted', 'request-started', 'request-complete']
                and kinds[-1] == 'peer-connection-closed'
                and all(kinds.count(kind) == 1 for kind in (*kinds[:3], kinds[-1])),
                'HTTP request lifetime')
        written = row['closeReason'] == 'response-write-complete'
        committed = row['vector'] == 'commit-close'
        require(kinds.count('response-write-complete') == int(written)
                and kinds.count('mutation-committed') == int(committed)
                and (not committed or (row['method'] == 'POST'
                                       and row['closeReason'] == 'response-withheld-after-commit')),
                'HTTP peer result differs from the event log')
        if committed:
            committed_ids.append(index)
        writes += written
        commits += committed
        redirects += row['vector'] in ('redirect', 'redirect-denied')
        targets += row['vector'] == 'redirect-target'
    require(commits == peer['committedMutations'] == uncertain_calls
            and writes == peer['completedResponseWrites'], 'HTTP peer repeated or lost a mutation or response')
    return {'requests': len(rows), 'completedWrites': writes, 'committedMutations': commits,
            'withheldResponseRequests': committed_ids, 'redirects': redirects, 'redirectTargets': targets}


def observed(identity, cases, peer):
    require(isinstance(cases, list) and 0 < len(cases) <= 128 and
            all(isinstance(case, str) and 0 < len(case) <= 96 and case.isprintable() for case in cases),
            'missing HTTP case list')
    uncertain = sum(name == 'uncertain' or name.endswith('-uncertain') for name in cases)
    return {'component': component(identity), 'cases': cases, 'peers': {'primary': peer_counts(peer, uncertain)}}


def c(read, checkout):
    result = passed(read('qualified.json'), 'latent.c.http-pair.qualification.v1')
    require(result['source']['head'] == checkout == result['nativeTuple']['sourceHead']
            and result['source']['tree'] == result['nativeTuple']['sourceTree']
            and result['independentClientCount'] == 2, 'C pair source or count')
    clients = result['clients']
    require([entry['client'] for entry in clients] == ['libfetch', 'libucl']
            and len({digest(entry['runtimeInputsDigest']) for entry in clients}) == 1,
            'C pair runtime identity')
    rows = {}
    for entry in clients:
        node = passed(entry['node'])
        name = entry['client']
        cases = [row['case'] for row in node['cases']]
        tail = ['early-close', 'sibling'] if name == 'libfetch' else ['file', 'glob']
        require(node['client'] == name and cases == ['normal', 'not-found', 'denied', *tail],
                'C typed HTTP cases')
        rows[name] = observed(node['component'], cases, node['peerShutdown'])
    return rows


def worker_shutdown(observed, primary, read):
    from tools.go_node_stop_probe import ZERO_FIELDS, interrupted, shutdown
    from tools.phase2_operator_process import WorkflowError

    retired = observed['shutdown']
    terminal = observed['terminal']
    require(observed['selectedRevision'] == primary and retired['clean'] is True and retired['reaped'] is True
            and retired['zeroOwners'] == dict.fromkeys(ZERO_FIELDS, 0)
            and retired['telemetryFlushed'] is True and retired['epochHelperJoined'] is True
            and terminal['cancellationAcknowledgementInferred'] is False
            and terminal['physicalRetirementSource'] == 'actual-node-shutdown-report',
            'Rust live worker shutdown ownership')
    if read is not None:
        original = passed(read('node/rust-thread-http-live-stop.json', digest(observed['observation']['sha256'])))
        try:
            require(original['selectedRevision'] == primary and shutdown(original['nodeShutdown']) == retired
                    and interrupted(original['invocation']) == terminal
                    and original['activation'] == original['invocation']['activation'] == 'rust-thread-http-stop',
                    'Rust live worker shutdown receipt')
        except WorkflowError as error:
            raise ValueError('Rust live worker shutdown report') from error
        for stage in (original['pending'], original):
            requests = stage['peer']['requests']
            require(sorted(row['vector'] for row in requests) == ['partial-body', 'pending-headers'],
                    'Rust live worker shutdown contact count')
        require(original['peer']['openConnections'] == 0
                and all(row['closeReason'] != 'peer-request-deadline' for row in original['peer']['requests']),
                'Rust live worker shutdown peer retirement')
    return {'liveStop': {'terminal': terminal, 'shutdown': retired}}


def worker_retirement(witness, read=None):
    if not any(key in witness for key in ('cancel', 'deadline', 'fresh')):
        return {}
    recovery = witness['foreignRecovery']
    count = 20 if 'liveStop' in witness else 18
    require(witness['acceptedPeerRequests'] == count and witness['foreignPeerRequests'] == 8
            and set(recovery) == {'cancel', 'deadline'}, 'unexpected Rust HTTP contact count')
    primary = witness['witness']['selectedRevision']
    foreign = recovery['cancel']['selectedRevision']
    # Route generations belong to the whole node. The second publication is
    # deployed first without grants and then with grants. Neither deployment
    # changes the primary's release, revision or publication.
    initial = primary['routeGeneration']
    require(isinstance(initial, str) and initial.isascii() and initial.isdecimal()
            and len(initial) <= 20 and 0 < int(initial) < 2**64 - 2, 'Rust HTTP initial route')
    updated = {**primary, 'routeGeneration': str(int(initial) + 2)}
    require(primary['publicationId'] != foreign['publicationId']
            and foreign['routeGeneration'] == updated['routeGeneration'], 'Rust HTTP foreign publication or route')
    costs = {}
    observations = {key: witness[key] for key in ('witness', 'cancel', 'drain', 'deadline', 'fresh')}
    observations.update({'foreign-' + key: row for key, row in recovery.items()})
    for key, row in observations.items():
        passed(row)
        if read is not None and key != 'witness':
            name = key.replace('foreign-', 'foreign-recovery-after-')
            original = read('node/rust-thread-http-' + name + '.json', digest(row['observation']['sha256']))
            require(all(original[field] == value for field, value in row.items() if field != 'observation'),
                    'Rust HTTP worker and summary differ')
        call = row['invocation']
        data = call['response']['data']
        expected = foreign if key.startswith('foreign-') else primary if key == 'witness' else updated
        require(row['selectedRevision'] == expected == data['resolvedRevision']
                and data['resolvedRevision']['releaseDigest'] == witness['component']['sha256']
                and data['consumption']['outboundRequests'] == (2 if key == 'cancel' else 4)
                and row['unjoinedAtReturn'] is (key in ('cancel', 'deadline', 'drain'))
                and call['processReaped'] is True and call['response']['outcomeKnown'] is True,
                'Rust HTTP changed revision, owner or dispatch count')
        if key in ('cancel', 'deadline'):
            code = 'cancelled' if key == 'cancel' else 'deadline-exceeded'
            require(row['interruption'] == {'kind': key, 'headersReleased': False, 'bodyReleased': key == 'deadline',
                                            'cancellation': 'accepted' if key == 'cancel' else None}
                    and call['exitCode'] == 4 and call['decoded'] is None and call['response']['error']['code'] == code
                    and data['terminalState'] == code.replace('-', '_'), 'Rust HTTP interrupted worker result')
        else:
            require(call['exitCode'] == 0 and list(call['decoded'][0]) == ['ok'], 'Rust HTTP fresh result')
        cost = row['runtimeCost']
        stacks = cost['guardedStacks']
        require(cost['reusableStores'] == 1 and cost['lifecycleRoots']['retired'] == 1
                and 0 < stacks['mappings'] == stacks['unmaps'] and 0 < stacks['mappedBytes'] == stacks['unmappedBytes'],
                'Rust HTTP worker physical retirement')
        costs[key] = cost
    stopped = worker_shutdown(witness['liveStop'], primary, read) if 'liveStop' in witness else {}
    return {'runtimeCosts': costs, 'acceptedRequests': count, 'foreignRequests': 8,
            'interrupted': ['cancelled', 'deadline-exceeded'], **stopped}


def rust(read, checkout):
    result = passed(read('qualified.json'))
    witness = passed(read('node/witness.json', result['signedWitness']['sha256']))
    require(result['formatVersion'] == 1 and witness['component'] == result['component']
            and witness['actualSignedSiblingProgress'] is True
            and passed(witness['drain'])['unjoinedAtReturn'] is True
            and witness['drain']['applicationYieldInserted'] is False,
            'Rust sibling or drain evidence')
    clients = {entry['package']: digest(entry['archiveSha256']) for entry in result['clients']}
    require(set(clients) == {'waki', 'golem-wasi-http'}, 'missing Rust clients')
    peers = {}
    if 'peers' in witness:
        for key in ('examples', 'foreign'):
            peer = read('node/' + key + '-peer-final.json')
            totals = peer_counts(peer, 0)
            source = witness['peers'][key]
            require(totals['requests'] == source['contacts'] and totals['completedWrites'] == source['completedWrites']
                    and source['mutations'] == 0 and source['allClosed'] is True, 'Rust HTTP peer summary')
            peers[key] = totals
    return {'worker': {'component': component(result['component']), 'archives': clients,
                       'siblingProgress': True, 'unjoinedAtReturn': True, 'peers': peers,
                       **worker_retirement(witness, read)}}


JAVA_WORKERS = {
    'activation-fibers': ('threads', 'threads_spin_join_and_thread_local_use_real_activation_fibers'),
    'fiber-io': ('fiber-io', 'host_imports_suspend_only_their_owned_callers'),
    'worker-libraries': ('worker-libraries', 'published_libraries_use_unchanged_default_workers'),
    'standard-timers': ('timers', 'standard_timers_recur_cancel_and_drain_owned_workers'),
}


def java_workers(reports):
    results = {}
    for folder, (fixture, case) in JAVA_WORKERS.items():
        base = f'java-{folder}/'
        build = reports.read(base + 'FIBERS-COMPILE.json')
        profile = ('teavm-activation-fibers-io-v1' if fixture in ('fiber-io', 'worker-libraries')
                   else 'teavm-activation-fibers-v1')
        require(build['fixture'] == fixture and build['profile'] == profile
                and build['status'] == 'component-built-unqualified' and build['nodeExecution'] == 'not-run',
                'unexpected Java fibre build')
        # The compile record has no execution verdict. Read the original
        # single-case signed test and its twelve activation budget samples.
        log = reports.read_bytes(base + 'signed-runtime.log').decode('utf-8')
        test = 'runtime::signed_java_' + case
        require(re.findall(r'^test ([\w:]+) \.\.\. ok$', log, re.M) == [test]
                and len(re.findall(r'^test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured;', log, re.M)) == 1,
                'missing signed Java fibre execution')
        rows = re.findall(r'^' + re.escape(profile) + r' iteration=(\d+) mode=(\d+) consumption=BudgetConsumption '
                          r'\{ cpu_fuel: (\d+), peak_memory_bytes: (\d+), wall_time_micros: (\d+),', log, re.M)
        require([(a, b) for a, b, *_ in rows] == [(str(i), str(j)) for i in range(3) for j in range(4)],
                'missing signed Java fibre call')
        costs = [dict(zip(('iteration', 'mode', 'fuel', 'peakMemoryBytes', 'wallMicros'), map(int, row), strict=True))
                 for row in rows]
        require(all(row['fuel'] and row['peakMemoryBytes'] for row in costs), 'missing Java budget')
        results[fixture] = dict(profile=profile, test=test, component=digest(build['componentDigest']),
                                source=digest(build['sourceDigest']), calls=costs)
    require(len({row['component'] for row in results.values()}) == len(JAVA_WORKERS), 'repeated Java programme')
    return results


def go_programmes():
    from tools import qualify_go_synchronization as go

    sync = [('ordinary', run, mode, 'success') for run in range(3) for mode in go.ORDINARY_MODES]
    sync.extend((name, 0, mode, outcome) for name, mode, outcome in go.EXTRA)
    modes = ('case', 'iteration', 'mode', 'outcome')
    return {
        'admission': (go.ADMISSION_CASE, 8, ('case', 'tenant', 'outcome'), go.ADMISSION_ROWS),
        'queued': (go.QUEUED_CASE, 20, ('case', 'tenant', 'index', 'outcome'), go.QUEUED_ROWS),
        'managed-timers': (go.MANAGED_TIMER_CASE, 43, modes, go.MANAGED_TIMER_ROWS),
        'synchronization': (go.CASE, 33, modes, sync),
    }


def go_runtime(read, checkout):
    """Use the signed programmes already executed alongside Go HTTP."""
    primary = 'go-component-activation-v5'
    negative = 'go-component-activation-v1'
    sources = None
    results = {}
    for name, (case, calls, fields, expected) in go_programmes().items():
        report = read(f'go-{name}-result/receipt.json')
        inputs = report['compilerInputsBefore']
        profiles = {primary, negative} if name == 'synchronization' else {primary}
        if sources is None:
            sources = report['sourceBefore']
        require(report['schemaVersion'] == f'lsf.go-{name}-reference.v1' and report['case'] == case
                and report['sourceRevision'] == checkout and sources
                and report['sourceBefore'] == report['sourceAfter'] == sources
                and inputs == report['compilerInputsAfter'] and set(inputs) == profiles
                and report['signedInvocations'] == calls, 'Go runtime source or campaign drift')
        rows = report['signedCases']
        require(len(rows) == len(expected) and all(row.keys() == set(fields) and all(
            type(row[field]) is type(value) and row[field] == value
            for field, value in zip(fields, values, strict=True))
            for row, values in zip(rows, expected, strict=True)), 'Go runtime outcomes')
        components = {}
        for profile in profiles:
            material = inputs[profile]
            require(material['profile'] == profile, 'Go runtime profile')
            components[profile] = {key: digest(material[key]) for key in
                                   ('sourceDigest', 'componentDigest', 'bindingDigest')}
        results[name] = dict(case=case, invocations=calls, observations=rows, components=components)
        if name in ('admission', 'queued'):
            require(report['tenantsShareManagerBackendAndCell'] is True and report['physicalCells'] == 1
                    and report['admissionRefusals'] == report['foreignCancellationControls'] == 2,
                    'Go shared cell controls')
        if name == 'queued':
            require(report['nodeQueueCeiling'] == 8 and report['observedMaximumQueued'] == 7
                    and components == results['admission']['components'], 'Go original queue owner')
            results[name]['maximumQueued'] = report['observedMaximumQueued']
        if name == 'managed-timers':
            require(report['timerCeiling'] == 2, 'Go timer ceiling')
        if name == 'synchronization':
            require(components[primary]['componentDigest'] != components[negative]['componentDigest'],
                    'Go checkpoint control used the same component')
    return results


def go(read, checkout):
    # The second suite reuses the first node, but replaces main.go and
    # compiles its own signed component. Bind it to the original report.
    second = passed(read('go-http-adversarial/qualification.json'), 'latent.go.http-adversarial.qualification.v1')
    first = passed(read('go-standard-http-signed/qualification.json', second['precedingQualification']['sha256']),
                   'latent.go.standard-http.build-qualification.v1')
    standard, adversarial = passed(first['node']), passed(second['node'])
    rows = {}
    for name, node, count in (('standard', standard, 33), ('adversarial', adversarial, 9)):
        require(node['suite'] == name and len(node['cases']) == count, 'Go HTTP suite')
        rows[name] = observed(node['artifact']['component.wasm'], node['cases'], node['peer'])
    build = second['build']
    artifacts = adversarial['artifact']
    require(second['componentCompilationPerformed'] is True and second['nativeCompilationPerformed'] is False
            and build['packageAssembled'] is True and standard['binaries'] == adversarial['binaries']
            and standard['artifact']['bindings.json'] == artifacts['bindings.json']
            and rows['standard']['component']['sha256'] != build['componentDigest']
            and all(build[key] == digest(artifacts[file]['sha256']) for key, file in (
                ('sourceDigest', 'source-inputs.json'), ('componentDigest', 'component.wasm'),
                ('observationDigest', 'build-observation.json'))), 'Go HTTP component drift')
    main = 'tools/fixtures/go-http-adversarial/main.go'
    require(main in second['materials'] and all(adversarial['sources'].get(path) == identity
            for group in (standard['sources'], second['materials']) for path, identity in group.items()),
            'Go HTTP source drift')
    calls = adversarial['adversarialCases']
    require([call['name'] for call in calls] == adversarial['cases']
            and all(call['revision']['releaseDigest'] == build['componentDigest'] for call in calls),
            'Go HTTP signed revision drift')
    rows['adversarial'].update(standardReport=second['precedingQualification']['sha256'],
                               source=build['sourceDigest'], entryPoint=digest(second['materials'][main]['sha256']))
    libraries = passed(read('go-http-libraries/qualification.json'), 'latent.go.http-libraries.qualification.v1')
    require(len(libraries['variants']) == 2, 'Go HTTP coordinate pair')
    for index, variant in enumerate(libraries['variants']):
        node = passed(variant['node'])
        require(node['suite'] == 'libraries' and node['binaries'] == standard['binaries']
                and node['artifact']['component.wasm'] == variant['component'],
                'Go HTTP library identity')
        rows['libraries-' + str(index)] = observed(variant['component'], node['cases'], node['peer'])
    return rows


def dotnet(read, checkout):
    rows = {}
    for name, suffix in (('async', ''), ('send', '-send'), ('pre-cancelled', '-async-cancel')):
        result = passed(read('dotnet-standard-http' + suffix + '/qualification.json'),
                        'latent.dotnet.standard-http.build-qualification.v1')
        node = passed(result['node'])
        require(result['requestApi'] == ('HttpClient.Send' if name == 'send' else 'HttpClient.SendAsync')
                and {'json', 'alternate-denied', 'uncertain', 'fresh'} <= set(node['cases'])
                and ('pre-cancelled' in node['cases']) == (name != 'async'), 'HttpClient method or cases')
        rows[name] = observed(node['artifact']['component.wasm'], node['cases'], node['peer'])
    return rows


def java(read, checkout):
    published = passed(read('java-published-http/qualification.json'), 'latent.java.published-http.qualification.v1')
    private = passed(read('java-private-http/qualification.json'), 'latent.java.private-http.qualification.v1')
    require(published['publishedClientInvocations'] == 26 and published['applicationTransportInjected'] is False
            and len(private['variants']) == 2, 'Java client coverage')
    rows = {}
    for key in ('httpRequest', 'webb'):
        client = published[key]
        require(len(client['cases']) == 13 and {'uncertain', 'redirect', 'fresh'} <= set(client['cases']),
                'Java HTTP factory cases')
        rows[key] = observed(client['component'], client['cases'], client['peer'])
    for variant in private['variants']:
        require(variant['originalsRemovedBeforeBuild'] is True and not variant['catalogueDataInputs']
                and variant['defaultClientTransportInjected'] is False
                and {'uncertain', 'redirect', 'private-handler-denied', 'fresh'} <= set(variant['cases']),
                'Java HTTP outside capture')
        rows['private-' + str(variant['ordinal'])] = observed(variant['component'], variant['cases'], variant['peer'])
    require(len(rows) == 4, 'Java duplicate variant')
    return rows


def scheduler(read, fetch):
    """Bind the two current scheduler programmes to the original Fetch node."""
    row = passed(read('scheduler/qualification.json'), 'latent.typescript.signed-scheduler.v1')
    require(row['native'] == fetch['nativeTuple'] and row['profile'] == fetch['runtimeProfile'],
            'different scheduler products')
    summary = {'compiler': {key: component(row['compiler'][key]) for key in
                           ('engine', 'engineReceipt', 'splicer', 'splicerReceipt')}}
    for name, count in (('lifecycle', 24), ('limits', 15)):
        programme = row['programmes'][name]
        evidence = passed(read(f'scheduler/{name}/node/qualification.json', programme['report']['sha256']))
        require(len(evidence['cases']) == programme['calls'] == count
                and evidence['artifact']['component'] == programme['component'], 'scheduler programme')
        summary[name] = {'component': component(programme['component']), 'source': digest(programme['source']),
                         'calls': count}
        if name == 'lifecycle':
            terminals = {case['name']: case['outcome']['terminal'] for case in evidence['cases']
                         if case['outcome']['terminal'] is not None}
            require(terminals == {'opaque-promise': 'guest-trap', 'callback-throw': 'guest-trap',
                                  'unhandled-rejection': 'guest-trap', 'root-rejection': 'guest-trap',
                                  'live-interval': 'deadline-exceeded'}, 'lifecycle terminals')
            summary[name]['terminals'] = terminals
        else:
            profiles = ['task', 'queue', 'native', 'timer', 'memory']
            require([item['name'] for item in evidence['profiles']] == profiles
                    and [(case['profile'], case['phase']) for case in evidence['cases']] ==
                    [(key, phase) for key in profiles for phase in ('bootstrap', 'boundary', 'fresh')],
                    'scheduler recovery missing')
            summary[name]['admitted'] = {item['name']: item['boundary']['admitted']
                                         for item in evidence['profiles'][:-1]}
            memory = evidence['profiles'][-1]['boundary']
            summary[name]['memory'] = {key: memory[key] for key in
                                       ('terminal', 'memoryBudget', 'bootstrapPeak', 'negativePeak')}
    return summary


def typescript(read, checkout, *, with_scheduler=False):
    result = passed(read('qualification.json'), 'latent.typescript.signed-fetch-subset.v1')
    node = passed(read('node/qualification.json', result['execution']['sha256']))
    require(node['signedExecution'] == node['providerExecution'] == 'passed'
            and result['cases'] == node['cases'], 'Fetch execution identity')
    profile = observed(result['component'], result['cases'], node['peer'])
    if with_scheduler:
        profile['scheduler'] = scheduler(read, result)
    return {'fetch': profile}
