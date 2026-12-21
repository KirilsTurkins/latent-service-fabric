"""Separate identical-guest node comparisons from SDK rebuilds on the same installed node."""
from __future__ import annotations

import base64
import functools
import json
import os
from pathlib import Path
import time

from tools.dev_workflow import paths, state
from tools.dev_workflow.common import digest, require
from . import guest_fixture as fixture, journey

SAMPLES = 100


def examples(source, service):
    cases = state.load(source, 'tests/scenarios.json')['scenarios']
    ordinary = [case for case in cases if case['expect']['category'] in ('success', 'declared-error')]
    selected = []
    for case in ordinary:
        require(case['service'] == service and not case['fixtures'], 'unexpected fixture dependency')
        payload = paths.read(source, case['input'], 65536)
        expected = paths.read(source, case['expect']['payload'], 65536)
        selected.append((case, payload, json.loads(expected)))
    require(len(selected) >= 3 and selected[0][0]['expect']['category'] == 'success'
            and selected[1][0]['expect']['category'] == 'success' and selected[0][1] != selected[1][1]
            and selected[2][0]['expect']['category'] == 'declared-error', 'missing alternating guest cases')
    return selected[:3]


def arguments(case, limits, activation):
    return ('invoke', '--service', case['service'], '--contract', case['contract'], '--function', case['function'],
            '--media-type', case['mediaType'], '--input', '-', '--activation-id', activation, '--budget-profile', 'phase3',
            '--budget-json', json.dumps(limits, separators=(',', ':')), '--rpc-timeout-ms',
            str(limits['wallTimeLimitMillis'] + 1000))


def denied(control, folder, sample, limits):
    case, data, _ = sample
    for key, value, code in [('tenant', 'different', 'permission-denied'),
                             ('token', 'synthetic-invalid-' + 'a' * 32, 'unauthenticated')]:
        config = state.load(folder.parent, 'client.json')
        config['profiles'][0][key] = value
        profile = fixture.save(folder / (key + '.json'), config)
        reply = fixture.request(control, profile, *arguments(case, limits, 'guest-denied-' + key),
                                data=data, expect='platform-failure')
        require(reply['error']['code'] == code and reply['data'] == {'activationId': 'guest-denied-' + key},
                'guest admission did not fail closed')


def invoke(call, sample, limits, publication, component, index):
    case, data, expected = sample
    activation = 'guest-cost-' + str(index)
    category = case['expect']['category']
    started = time.monotonic_ns()
    result = call(*arguments(case, limits, activation), data=data, expect=category)['data']
    elapsed = time.monotonic_ns() - started
    revision = result['resolvedRevision']
    require(result['activationId'] == activation and revision['publicationId'] == publication
            and revision['releaseDigest'] == component, 'guest revision changed')
    payload = (result['declaredError'] if category == 'declared-error' else result)['payload']
    raw = base64.b64decode(payload['data'], validate=True)
    require(payload['encoding'] == 'base64' and payload['mediaType'] == case['mediaType']
            and len(raw) == int(payload['byteLength']) and json.dumps(json.loads(raw), sort_keys=True) ==
            json.dumps(expected, sort_keys=True), 'wrong guest output')
    cost = result['consumption']
    return {'callerNs': elapsed, **{key: int(cost[key]) for key in
            ('cpuFuel', 'wallTimeMicros', 'peakMemoryBytes', 'childCalls', 'outboundRequests')}}


def ticks(pid):
    fields = Path(f'/proc/{pid}/stat').read_text('ascii').rsplit(')', 1)[1].split()
    return int(fields[11]) + int(fields[12])


def trial(pid, control, folder, config, sample, limits, publication, component):
    call = functools.partial(fixture.request, control, folder.parent / 'client.json')

    def inventory():
        return call('node', 'get', config['nodeId'])['data']['inventory']

    before = inventory()
    require(before['health']['ready'] and not before['cacheEntries'], 'expected fresh guest cache')
    cold = invoke(call, sample[0], limits, publication, component, 0)
    denied(control, folder, sample[1], limits)
    failure = invoke(call, sample[2], limits, publication, component, 1)
    retry = invoke(call, sample[1], limits, publication, component, 2)
    start_ticks = ticks(pid)
    started = time.monotonic_ns()
    rows = [invoke(call, sample[index % 2], limits, publication, component, index + 3) for index in range(SAMPLES)]
    elapsed = time.monotonic_ns() - started
    node_cpu = (ticks(pid) - start_ticks) * 10**9 // os.sysconf('SC_CLK_TCK')
    after = inventory()
    cache = after['cacheSummary']
    require(int(cache['hits']) == SAMPLES + 2 and int(cache['misses']) == 1 and int(cache['entries']) == 1
            and not int(cache['preparing']) and not int(after['quotas']['usage']['activeActivations']),
            'unexpected compilation, denial or outstanding guest')
    return {'first': cold, 'failure': failure, 'retry': retry, 'warm': rows, 'nodeCpuNs': node_cpu,
            'windowNs': elapsed, 'cache': {key: int(cache[key]) for key in
            ('sourceBytes', 'compiledImageBytes', 'metadataBytes', 'hits', 'misses')}}


def compare(workspace, component, engines):
    results = {}
    with fixture.prepare(workspace, component) as (folder, config, bundle, source, descriptor):
        # Hold the compiler and lease fixed even for the separate guest rebuild.
        # The installed end-to-end trials measure the foreground profile as shipped.
        if config.get('engine', {}).get('optimization') == 'fast-compile':
            del config['engine']['optimization']
            if config['supplyChain'].get('clockLeaseSeconds') == 2:
                del config['supplyChain']['clockLeaseSeconds']
        control = fixture.binaries(workspace) / 'latent'
        sample = examples(source, descriptor['service'])
        limits = state.load(source, descriptor['artifacts']['capsule'])['execution']['limits']
        for name, engine in engines.items():
            current = folder / name
            current.mkdir(mode=0o700)
            if not bundle:
                fixture.copy_data(folder / 'snapshot', current / 'data')
            with fixture.node(engine, current, config) as pid:
                if bundle:
                    call = functools.partial(fixture.request, control, folder / 'client.json')
                    deployment = state.load(source, descriptor['artifacts']['deployment'])
                    publication = fixture.admit(call, bundle, deployment, component)
                else:
                    publication = state.load(workspace, 'last-deployment.json')['publication']
                results[name] = trial(pid, control, current, config, sample, limits, publication, component)
    return {'component': component, 'inputs': [digest(data) for _, data, _ in sample],
            'expected': [digest(json.dumps(expected, sort_keys=True).encode()) for _, _, expected in sample],
            'measurements': results}


def run(clients, folders, language):
    results = {}
    for template in ('greeting', 'shipping'):
        projects = {}
        workspaces = {}
        timings = {}
        components = {}
        try:
            for side, app in clients.items():
                name = 'cost-' + template
                parent = folders[side]
                app.call(parent, 'new', name, '--lang', language, '--template', template, approve=('download',))
                directory = projects[side] = parent / name
                reply = app.call(directory, 'run', '--offline', approve=journey.TEST)
                timings[side] = app.rows[-1]
                workspaces[side] = fixture.installed(reply)
                components[side] = reply['build']['artifacts']['component']
            engines = {side: fixture.binaries(workspace) / 'latentd' for side, workspace in workspaces.items()}
            reference = compare(workspaces['reference'], components['reference'], engines)
            rebuilt = compare(workspaces['candidate'], components['candidate'], {'candidate': engines['candidate']})
            require(reference['inputs'] == rebuilt['inputs'] and reference['expected'] == rebuilt['expected'],
                    'guest rebuild changed its workload')
            results[template] = {'build': timings, 'fixedGuest': reference, 'rebuiltGuest': rebuilt}
            print(language, template, 'checked guest trials', flush=True)
        finally:
            for side, directory in projects.items():
                journey.stop(clients[side], directory)
    return results
