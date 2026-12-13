"""Read the signed scheduler campaigns from the original language jobs."""
import re

from tools.sdk_network_cases import digest, require, zero


C_WORKERS = ('pthread', 'c11', 'mixed', 'invalid', 'pressure', 'root-return', 'application-error',
             'root-trap', 'fresh-root-trap', 'callback-trap', 'fresh-callback-trap', 'cancel',
             'fresh-cancel', 'deadline', 'fresh-deadline', 'sync-pthread', 'sync-mixed', 'fresh-sync')


def c_workers(result):
    from tools.c_guest.threading import IMPORTS, PROFILE
    from tools.c_thread_runtime_fixture import LIMITS

    workers = result['threadRuntime']
    native = workers['native']
    require(len(native) == 5 and all(entry['node']['native'] == native for entry in result['clients'])
            and workers['profile'] == PROFILE and workers['limits'] == LIMITS
            and workers['cleanShutdown'] is True, 'C worker products differ')
    calls = workers['calls']
    labels = ['authority-0', 'authority-1', *C_WORKERS]
    require([call['activation'] for call in calls] == ['c-thread-' + label for label in labels]
            and tuple(call['missingCapability'] for call in calls[:2]) == IMPORTS,
            'C worker lifecycle coverage')
    exits = dict.fromkeys(('authority-0', 'authority-1', 'root-trap', 'callback-trap', 'cancel', 'deadline'), 4)
    exits['application-error'] = 3
    for label, call in zip(labels, calls, strict=True):
        require(call['exitCode'] == exits.get(label, 0)
                and call['retirement'] == {'activation': call['activation'], 'physicalOwnersAfter': 0,
                                          'activeProviderCountersAfter': 0}, 'C worker outcome or retirement')
    return {'component': digest(workers['component']['sha256']), 'source': digest(workers['source']),
            'profile': PROFILE, 'limits': LIMITS, 'calls': calls}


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


DOTNET = {
    'dotnet-ordinary-runtime': ('Ordinary Console RNG and Task qualification',
                                'dotnet-task-runtime', 'dotnetTaskRuntime'),
    'dotnet-published-tasks': ('Published Polly default retry and timer factories',
                               'dotnet-published-tasks', 'dotnetPublishedTasks'),
}


def dotnet_tasks(reports, checkout, owner):
    from tools.dotnet_published_task_fixture import CASES
    from tools.dotnet_task_runtime_fixture import QUALIFICATION_CASES

    _, folder, key = DOTNET[owner]
    published = key == 'dotnetPublishedTasks'
    expected = CASES if published else QUALIFICATION_CASES
    programme = 'published-tasks' if published else 'tasks'
    result = reports.read(folder + '/qualified.json')
    require(result['schemaVersion'] == f'latent.dotnet.{programme}.qualification.v1'
            and result['source']['head'] == checkout and result['status'] == 'passed'
            and result['profile'] == 'dotnet-stackful-task-wait-v1'
            and result['applicationSchedulerReplacement'] is result['httpAuthorityAdded'] is False,
            'unexpected .NET runtime scope')
    component = digest(result['component']['sha256'])
    node = reports.read(folder + '/node/workflow.json', result['workflow']['sha256'])
    denial = node['dotnetTaskRuntimeAuthority']['denied']
    rows = node[key]['cases']
    require(node['status'] == node[key]['status'] == 'passed' and node['nodeShutdown']['reaped'] is True
            and node['nodeShutdown']['record']['clean'] is True and denial['exitCode'] == 4
            and denial['response']['outcomeKnown'] is True and denial['processReaped'] is True
            and result['invocations'] == len(node['invocations'])
            and [row['mode'] for row in rows] == list(expected), '.NET authority or retirement')
    calls = []
    for row in rows:
        mode = row['mode']
        call = row['invocation']
        response = call['response']
        retired = row['retirement']
        inventory = retired['inventory']
        require(call in node['invocations'] and call['processReaped'] is True
                and retired['phase'] == call['activation'] + '-retired'
                and zero(inventory['queueDepth']) and inventory['cellCapacity']
                and all(cell['observationAvailable'] is True and all(zero(cell[k]) for k in
                        ('active', 'queueDepth', 'quarantined')) for cell in inventory['cellCapacity']),
                'unretired .NET task call')
        if mode == 'attached-fault-at-root':
            require(call['exitCode'] == 4 and response['category'] == 'platform-failure'
                    and response['outcomeKnown'] is True, 'missing .NET root failure')
            calls.append(dict(mode=mode, outcome='platform-failure'))
            continue
        require(call['exitCode'] == 0 and response['category'] == 'success'
                and response['data']['resolvedRevision']['releaseDigest'] == component,
                'different .NET component')
        budget = response['data']['consumption']
        calls.append(dict(mode=mode, outcome='success', fuel=int(budget['cpuFuel']),
                          peakMemoryBytes=int(budget['peakMemoryBytes']), wallMicros=int(budget['wallTimeMicros'])))
    return dict(profile=result['profile'], component=component, calls=calls, deniedBeforeGrant=True,
                cleanShutdown=True)
