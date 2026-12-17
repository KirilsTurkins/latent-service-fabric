"""Verify the original process identity, sample intervals and resident byte counts for signed socket clients."""
import re

from tools.dev_workflow.common import integer, require, sha
from tools.phase2_operator_process import WorkflowError
from tools.sdk_runtime_costs import SESSION_BYTES, isolated_call


ROLLUP = ('rssBytes', 'pssBytes', 'privateCleanBytes', 'privateDirtyBytes', 'sharedCleanBytes', 'sharedDirtyBytes')
GROUP = ('rssBytes', 'highWaterRssBytes', 'threads', 'handles', 'tcpConnections', 'processes')


def nanos(value):
    require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value), 'invalid process sample timestamp')
    return integer(int(value), 1, 2**64 - 1)


def checked_memory(memory, context):
    require(type(memory) is dict and set(memory) == set(SESSION_BYTES)
            and all(type(value) is int and 0 <= value < 2**64 for value in memory.values())
            and memory['session_native_confirmed_bytes'] <= memory['session_native_reserved_bytes'], context)
    return memory


def report(case, samples, executable, provider, *, synchronous=False):
    require(all('node' in row for _, row in samples), 'resident samples lost their process identity')
    node = samples[0][1]['node']
    require(sha(node['executableSha256']) == sha(executable), 'sampled node differs from installed executable')
    integer(node['processId'], 1, 2**32 - 1)
    nanos(node['startTimeTicks'])
    previous = 0
    checkpoints = []
    for phase, row in samples:
        require(row['node'] == node, 'sampled node identity changed during invocation')
        begin, end = nanos(row['beganMonotonicNanos']), nanos(row['finishedMonotonicNanos'])
        require(previous <= begin <= end, 'process sample intervals overlap or run backwards')
        previous = end
        group = {key: integer(row[key], 0, 2**64 - 1) for key in GROUP}
        require(0 < group['rssBytes'] <= group['highWaterRssBytes']
                and group['processes'] > 0 and group['threads'] > 0, 'missing original process group')
        rollup = row['rootRollup']
        if 'bytes' in rollup:
            require(set(rollup) == {'bytes'} and set(rollup['bytes']) == set(ROLLUP), 'incomplete Linux residency rollup')
            values = {key: integer(rollup['bytes'][key], 0, 2**64 - 1) for key in ROLLUP}
            require(0 < values['rssBytes'] and values['pssBytes'] <= values['rssBytes']
                    and values['privateCleanBytes'] + values['privateDirtyBytes'] <= values['rssBytes'],
                    'invalid original resident bytes')
        else:
            require(rollup in ({'unavailable': 'permission-denied'}, {'unavailable': 'smaps-rollup-unavailable'}),
                    'unknown Linux residency rollup result')
        rss, peak = row.get('rootRssBytes'), row.get('rootHighWaterRssBytes')
        if rss is not None or peak is not None:
            integer(rss, 1, 2**64 - 1)
            integer(peak, rss, 2**64 - 1)
        checkpoints.append({'phase': phase, 'beganMonotonicNanos': str(begin), 'finishedMonotonicNanos': str(end),
                            'processGroup': group, 'rootRssBytes': rss, 'rootHighWaterRssBytes': peak,
                            'rootRollup': rollup})
    result = {'case': case, 'node': node, 'checkpoints': checkpoints, 'connectedProvider': provider}
    for phase, row in samples:
        if 'sessionMemory' in row:
            require(phase in ('connected', 'parked'), 'unexpected held session phase')
            memory = row['sessionMemory']
            if memory != {'unavailable': 'accounting-busy'}:
                checked_memory(memory, 'invalid held session memory')
            result['sessionMemory'] = memory
    if any('runtimeCounters' in row for _, row in samples):
        require(len(samples) == 3 and all('runtimeCounters' in row for _, row in samples), 'incomplete runtime samples')
        try:
            result['runtimeCost'] = isolated_call(*(row['runtimeCounters'] for _, row in samples), synchronous=synchronous)
        except WorkflowError as error:
            raise ValueError(str(error)) from error
    return result


def client(case, row, executable, *, synchronous=False):
    if 'nodeProcessTree' not in row:
        return None
    raw = row['nodeProcessTree']
    require(raw.get('requestReceived') is True or raw.get('peerAccepted') is True, 'missing original held peer')
    samples = [(phase, raw[key]) for phase, key in (('before', 'before'), ('connected', 'pendingRead'), ('after', 'after'))]
    if executable is None and all('node' not in frame and 'rootRollup' not in frame for _, frame in samples):
        return None
    before, after = raw['providerBeforeSample'], raw['providerAfterSample']
    for counters in (before, after):
        for key in ('connections', 'pendingOperations', 'owners', 'quarantined', 'waitingReads'):
            integer(counters[key], 0, 2**64 - 1)
        require(counters['connections'] == counters['pendingOperations'] == 1
                and counters['owners'] > 0 and counters['quarantined'] == 0, 'original connection did not span OS scan')
    for key in ('before', 'after'):
        for name in ('providerBeforeSample', 'providerAfterSample'):
            require(raw[key][name] == dict.fromkeys(before, 0), 'stream remained active during idle process sample')
    return report(case, samples, executable, {'beforeSample': before, 'afterSample': after}, synchronous=synchronous)


def java(rows, executable):
    case = 'mail-cost-direct'
    if case not in rows:
        return None
    row = rows[case]
    held = row['pendingRead']
    require(held['waitingReads'] == held['connections'] == 1 and int(row['consumption']['outboundRequests']) == 1,
            'missing original Angus pending read')
    samples = [('before', row['cost']['before']), ('connected', held['nodeProcessTree']), ('after', row['cost']['after'])]
    if all('node' not in frame and 'rootRollup' not in frame for _, frame in samples):
        return None  # The original Angus control recorded only group RSS.
    return report(case, samples, executable, {'connections': held['connections'], 'waitingReads': held['waitingReads']})


def typescript(measured, component, executable, rounds=None):
    if measured is None:
        return None
    call = measured['parkedInvocation']
    require(measured['cleanShutdown'] is True and call['resolvedRevision']['releaseDigest'] == component
            and call['reachable'] is True and call['peerContacts'] == int(call['consumption']['outboundRequests']) == 1,
            'missing original parked npm invocation')
    phases = ('before-first-call', 'after-first-calls', 'parked', 'retired')
    require([point['phase'] for point in measured['checkpoints']] == list(phases), 'missing original npm residency sample')
    samples = []
    for point in measured['checkpoints']:
        expected = int(point['phase'] == 'parked')
        require(point['waitingReads'] == point['counters']['stream_connections'] == expected and point['quarantined'] == 0,
                'npm provider and operating system samples differ')
        session = {'sessionMemory': point['sessionMemory']} if 'sessionMemory' in point else {}
        samples.append((point['phase'], {**point['processGroup'], **session, 'node': point['node'],
                        'beganMonotonicNanos': point['beginNanos'], 'finishedMonotonicNanos': point['endNanos'],
                        'rootRssBytes': point['rootRssBytes'], 'rootHighWaterRssBytes': point['rootHighWaterRssBytes'],
                        'rootRollup': point['rootRollup']}))
    held = measured['checkpoints'][2]
    result = report('parked', samples, executable, {'connections': held['counters']['stream_connections'],
                                                    'waitingReads': held['waitingReads']})
    if any('runtimeCounters' in point for point in measured['checkpoints']):
        require(rounds and len(rounds) == 2, 'missing npm saturation rounds')
        result['runtimeCostWithRefusal'] = []
        prior = measured['checkpoints'][1]
        for pair in rounds:
            baseline = prior.get('runtimeCounters')
            pending, prior = pair['parked'], pair['retired']
            require(pending['node'] == prior['node'] == held['node'], 'npm runtime node changed')
            try:
                cost = isolated_call(baseline, pending.get('runtimeCounters'), prior.get('runtimeCounters'),
                                     competing_refusal=True)
            except WorkflowError as error:
                raise ValueError(str(error)) from error
            result['runtimeCostWithRefusal'].append(cost)
    return result
