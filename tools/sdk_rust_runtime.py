"""Read the signed Rust scheduler observations without rerunning the compiler or guests."""
import io
import json
import zipfile

from tools import sdk_network_qualification as actions
from tools.sdk_network_cases import digest, require
from tools.sdk_runtime_costs import KINDS, retired_cost

OWNER = 'rust-thread-runtime'
JOB = 'Build and execute the normal Rust SDK ThreadPool package'
LIMITS = {'queuedWork': 'queued_work', 'nativeOwners': 'native_owners'}
PROBES = {'spin-hint', 'join-poll', 'scoped-join-poll', 'try-recv-empty', 'try-iter-empty',
          'try-send-full', 'once-poll', 'once-lock-poll', 'lazy-lock-poll'}


def costs(calls):
    result = {}
    for call in calls:
        key, cost = call['activation'], call['cost']
        stacks = cost['guardedStacks']
        require(key not in result and call['physicalRetirementObserved'] is True
                and cost['reusableStores'] == cost['lifecycleRoots']['retired'] > 0
                and stacks['mappings'] == stacks['unmaps'] and stacks['mappedBytes'] == stacks['unmappedBytes']
                and set(cost['peakSums']) == set(cost['refusedRoots']) == set(KINDS),
                'incomplete Rust call retirement')
        result[key] = cost
    return result


def compare(calls):
    observed = costs(calls)
    cold = observed['pools-cold']
    warm = observed['pools-hot']
    plain = observed['after-error']
    require(plain['peakSums'] == {key: int(key == 'native_owners') for key in KINDS}
            and plain['guardedStacks']['mappings'] == 1
            and all(item['peakSums']['executors'] >= 2 for item in (cold, warm))
            and all(item['reusableStores'] == 1 for item in (cold, warm, plain)),
            'Rust baseline or independent pools missing')
    return {'cold': cold, 'warm': warm, 'noWorkers': plain}


def application(read, root, prefix, node, links=None):
    links = links or {}
    path = prefix + 'application-build/'
    build = read(path + 'BUILD-COMPLETE.json', links.get('buildRecord'))
    component = read(path + 'rust-thread-component.json', links.get('componentRecord'))
    signed = read(prefix + node + '/qualified.json', links.get('nodeRecord'))
    require(component['profile'] == 'rust-standard-owned-thread-v1' and build['packageAssembled'] is True
            and signed['status'] == 'passed' and signed['native'] == root['host']['products']
            and signed['component']['sha256'] == build['componentDigest'] == digest(component['componentDigest'])
            and build['sourceDigest'] == digest(component['sourceDigest']), 'mixed Rust runtime build or node')
    return {'component': component, 'componentBytes': signed['component']['bytes'],
            'buildSeconds': build['buildSeconds'], 'binding': digest(build['sdkBindingDigest']),
            'observation': digest(build['observationDigest'])}, signed['programme']


def polling_costs(read, component, calls):
    prefix = 'polling/node-polling/'
    before = read(prefix + 'retirement-pools-after-error.json')['providerUsage']['counters']
    result = {}
    for call in calls:
        key = call['activation']
        require(call['physicalRetirementObserved'] is True and key not in result,
                'unexpected polling activation')
        invocation = read(prefix + 'invocation-' + call['activation'] + '.json')
        after = read(prefix + 'retirement-' + call['activation'] + '.json')['providerUsage']['counters']
        data = invocation['response']['data']
        require(data['resolvedRevision']['releaseDigest'] == component and invocation['decoded'] == call['typedResult'],
                'polling component or result changed')
        # Older single-tenant calls retained guest and OS samples only.
        cost = {}
        if 'cost' in call:
            cost = retired_cost(before, after)
            require(cost['lifecycleRoots']['retired'] == 1
                    and all(call['cost'][name] == value for name, value in cost.items()), 'polling root cost differs')
        consumption = data['consumption']
        result[key] = {**cost, 'clientNanos': int(invocation['elapsedNanos']), 'wallMicros': int(consumption['wallTimeMicros']),
                       'cpuFuel': int(consumption['cpuFuel']), 'guestPeakBytes': int(consumption['peakMemoryBytes'])}
        before = after
    return result


def buffered_output(read, root, calls):
    reference = root['nativeTimedWaitReference'].get('bufferedOutput')
    names = root['polling'].get('bufferedOutput')
    if reference is None and names is None:
        return []
    expected = [('flush-baseline', 'examples', 'flush-ok'),
                ('flush-interrupted', 'examples', 'flush-error'),
                ('foreign-after-flush', 'foreign', 'flush-ok'),
                ('foreign-flush-interrupted', 'foreign', 'flush-error'),
                ('original-after-flush', 'examples', 'flush-ok')]
    require(reference == {'flush-ok': 'flushed=8', 'flush-error': 'observed flush panic'}
            and names == [key for key, _, _ in expected]
            and [(c['activation'], c['tenant'], c['argument']) for c in calls] == expected,
            'incomplete buffered output sequence')
    for call in calls:
        require(call['physicalRetirementObserved'] is True and call['cost']['lifecycleRoots']['retired'] == 1,
                'buffered output not retired')
        row = read('polling/node-polling/invocation-' + call['activation'] + '.json')
        if call['argument'] == 'flush-error':
            response = row.get('response', {})
            require(row['exitCode'] == 4 and response.get('data', {}).get('terminalState') == 'guest_trap'
                    and response.get('error', {}).get('code') == 'guest-trap' and call['typedResult'] is None,
                    'buffered output failure lost after detach')
        else:
            require(row['exitCode'] == 0 and call['typedResult'] == [{'ok': 'flush pending'}],
                    'buffered output recovery failed')
    return names


def workers(read, root):
    primary, calls = application(read, root, '', 'node')
    require(primary['component'] == root['component'] and calls == root['signedCalls'], 'worker summary differs')
    refs = root['nativeTimedWaitReference']['publicPolling']
    polling, probes = application(read, root, 'polling/', 'node-polling', root['polling'])
    repeat = root['polling'].get('repeatProbes', [])
    expected = [(arg, arg + '-sibling-progress', 'examples') for arg in refs]
    expected.extend((arg, prefix + '-' + arg, tenant) for arg in repeat
                    for prefix, tenant in (('foreign', 'foreign'), ('fresh', 'examples')))
    boundary = 5 + len(expected)
    drain = buffered_output(read, root, probes[boundary:])
    require(PROBES <= refs.keys() and root['polling']['signedCalls'] == len(probes) == boundary + len(drain)
            and root['polling']['probes'] == list(refs)
            and [(c['argument'], c['activation'], c['tenant']) for c in probes[5:boundary]] == expected
            and all(c['typedResult'] == [{'ok': refs[c['argument']]}] for c in probes[5:boundary]),
            'Rust signed polling differs from the native reference')
    if 'exchange' in refs:
        locks = ['atomic-handshake', 'exchange', 'weak-exchange']
        if 'swap' in refs or 'read-before-retry' in refs:
            locks.extend(['swap', 'read-before-retry'])
        if 'scalar-fold' in refs:
            locks.append('scalar-fold')
        if 'ticket-lock' in refs or 'word-lock' in refs:
            locks.extend(['ticket-lock', 'word-lock'])
        require(repeat == locks and all('cost' in c for c in probes),
                'missing cross-tenant atomic polling')
    parked = root['parkedWorkers']
    delta = parked['park-held']['guestPeakBytes'] - parked['park-empty']['guestPeakBytes']
    require(delta >= 2 * 1024**2 and all(view['runtime']['runtime_roots'] == 1
            and view['reusableSessionSlots']['parked'] + 1 == view['reusableSessionSlots']['retired']
            for view in parked.values()), 'Rust parked worker ownership')
    return {'workers': {**primary, 'comparison': compare(calls), 'signedCalls': len(calls)},
            'polling': {**polling, 'costs': polling_costs(read, polling['component']['componentDigest'], probes[5:]),
                        'signedCalls': len(probes), 'repeatProbes': repeat, 'bufferedOutput': drain,
                        'probes': refs, 'atomicLoops': root['outsideCrate'].get('atomicLoops')},
            'dependency': root['outsideCrate'], 'parked': parked, 'parkedGuestDeltaBytes': delta,
            'cellPressure': root['cellPressure']}


def timers(read, root):
    results = {}
    for app in root['applications']:
        case = app['case']
        require(case in ('overlap', 'reuse') and case not in results and len(app['nodes']) == 2,
                'unexpected Rust timer application')
        prefix = case + '/'
        build, first = application(read, root, prefix, 'node-1')
        origin = app['original']
        require(app['component'] == build['component'] and origin['preparedStandardLibrary'] == root['sysroot']
                and origin['originalCore'] == build['component']['originalCoreDigest'], 'timer object origin')
        second = read(prefix + 'node-2/qualified.json')
        require(second['component']['sha256'] == build['component']['componentDigest']
                and second['native'] == root['host']['products'] and second['status'] == 'passed',
                'second Rust timer node differs')
        comparisons = []
        for calls, summary in zip((first, second['programme']), app['nodes'], strict=True):
            expected = [{'ok': f"outside-timer-{case}:{app['reference']['value']}"}]
            require(calls == summary['calls'] and len(calls) == 6 and calls[-1]['tenant'] == 'foreign'
                    and all(calls[i]['typedResult'] == expected for i in (0, 1, 4, 5)), 'timer reference differs')
            comparisons.append(compare(calls))
        limits = {}
        for dimension, cut in app['capacityRefusals'].items():
            key = LIMITS.get(dimension, dimension)
            calls = cut['calls']
            observed = list(costs(calls).values())
            require([c['tenant'] for c in calls] == ['examples', 'foreign', 'examples']
                    and observed[0]['refusedRoots'][key] == 1
                    and observed[0]['peakSums'][key] <= cut['limits'][dimension] < app['installedLimits'][dimension]
                    and all(not any(item['refusedRoots'].values()) for item in observed[1:]),
                    'Rust timer refusal or fresh recovery missing')
            limits[key] = {'limit': cut['limits'][dimension], 'peaks': observed[0]['peakSums'],
                           'freshCalls': len(calls) - 1}
        require(set(limits) == set(KINDS), 'incomplete timer limits')
        results[case] = {**build, 'comparisons': comparisons, 'capacity': limits,
                         'dependency': app['capture']['outsideCrate'], 'timer': app['reference']['releasedTimer'],
                         'executor': app['reference']['releasedExecutor'], 'signedCalls': 12 + len(limits) * 3}
    require(set(results) == {'overlap', 'reuse'}, 'missing timer pair')
    return results


def collect(run_id, head, checkout):
    run = json.loads(actions.api(f'runs/{run_id}'))
    require(run['id'] == run_id and run['head_sha'] == head and run['event'] == 'pull_request'
            and run['repository']['full_name'] == actions.REPOSITORY
            and run['path'] == f'.github/workflows/{OWNER}.yml', 'unexpected Rust runtime workflow')
    report = {'head': head, 'checkout': checkout, 'run': run_id, 'attempt': run['run_attempt'],
              'url': run['html_url'], 'status': run['conclusion'] or 'in-progress'}
    if run['conclusion'] != 'success':
        return report
    artifacts = actions.collection(json.loads(actions.api(f'runs/{run_id}/artifacts?per_page=100')), 'artifacts')
    for case, reader in (('waits', workers), ('timers', timers)):
        job = actions.completed_job(run, f'{JOB} ({case})')
        require(job and job['conclusion'] == 'success', 'missing signed Rust workload')
        actions.source_checkout(actions.api(f"jobs/{job['id']}/logs", 32 * 1024**2), head)
        # Actions uses github.sha in the artifact name, but explicitly checks out the PR head.
        item = actions.signed_artifact(artifacts, f'rust-normal-package-{case}-{checkout}', job, head)
        size = item['size_in_bytes']
        require(0 < size <= 8 * 1024**2, 'Rust thread report archive too large')
        data = actions.api(f"artifacts/{item['id']}/zip", size)
        require(len(data) == size and actions.sha(data) == digest(item['digest']), 'Rust thread archive integrity')
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            reports = actions.Reports(archive)
            root = reports.read('qualified.json')
            require(root['status'] == 'passed' and root['host']['compiledSource'] == head, 'Rust host differs')
            report[case] = {'job': job['id'], 'artifact': item['id'], 'digest': item['digest'],
                            'sysroot': digest(root['sysroot']), 'host': root['host']['products'],
                            **reader(reports.read, root), 'members': reports.read_digests}
    return {**report, 'status': 'passed'}


def markdown(report):
    lines = ['## Rust worker and timer measurements', '',
             f"[Signed job results]({report['url']}) and [per-call costs](rust-runtime.json)", '']
    if report['status'] != 'passed':
        return lines + ['Workflow status ' + report['status'], '']
    waits = report['waits']
    rows = [('Waits', waits['workers']['comparison'])]
    for case in ('reuse', 'overlap'):
        for i, sample in enumerate(report['timers'][case]['comparisons'], 1):
            rows.append((f'Timer {case} {i}', sample))
    lines.extend(['Times include the client round trip. The no-worker call returns a greeting on the warm node.',
                  'Stack bytes count all mappings created and released during the warm pool call.', '',
                  '| Programme | Cold ms | Warm ms | No workers ms | Warm guest peak bytes | Stack bytes | Native owners |',
                  '| --- | ---: | ---: | ---: | ---: | ---: | ---: |'])
    for name, row in rows:
        warm = row['warm']
        times = ' | '.join(f"{row[key]['clientNanos'] / 1e6:.2f}" for key in ('cold', 'warm', 'noWorkers'))
        lines.append(f"| {name} | {times} | {warm['guestPeakBytes']} | {warm['guardedStacks']['mappedBytes']} "
                     f"| {warm['peakSums']['native_owners']} |")
    lines.extend(['', f"Keeping a 2 MiB allocation parked added {waits['parkedGuestDeltaBytes']:,} bytes "
                  'to the observed guest peak. Both timer programmes exercised seven resource limits each, '
                  'with a foreign and local call after each refusal.', ''])
    return lines
