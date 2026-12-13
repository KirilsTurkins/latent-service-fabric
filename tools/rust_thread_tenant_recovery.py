"""Two independently authorized tenants on one Rust worker cell."""
import time
from contextlib import ExitStack

from tools import resource_tenant_node
from tools.phase2_operator_process import read_json, require, write_json
from tools.qualify_resource_tenants import client_for_foreign
from tools.rust_capsule_node import NODE_ID, call, deploy, finish_call, sample, start_call
from tools.socket_client_tenant_recovery import credential

KINDS = ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners')


def retired_cost(before, after, *, grouped=False):
    """Measure one isolated root, or the parked root and two queued calls together."""
    roots = 3 if grouped else 1

    def delta(key):
        first, last = int(before[key]), int(after[key])
        require(0 <= first <= last < 2**64 - 1, 'rust-worker-reset-or-saturated-counter')
        return last - first

    require(delta('broker_store_reuse_reports') == roots and delta('broker_store_quarantine_reports') == 0
            and all(int(row['runtime_roots']) == 0
                    and int(row['broker_reusable_session_slots']) == int(row['broker_session_limit'])
                    for row in (before, after)), 'rust-worker-settled-store-count')
    peaks = {name: delta('closed_runtime_' + name + '_peak_sum') for name in KINDS}
    refused = {name: delta('closed_runtime_' + name + '_refused_roots') for name in KINDS}
    require(all(count <= roots for count in refused.values()) and sum(peaks.values()) <= 8192 * roots,
            'rust-worker-closed-root-accounting')
    maps = delta('broker_stack_maps')
    mapped = delta('broker_stack_mapped_bytes')
    require(maps >= roots and mapped > 0 and maps == delta('broker_stack_unmaps')
            and mapped == delta('broker_stack_unmapped_bytes')
            and all(int(row['broker_stack_maps']) == int(row['broker_stack_unmaps'])
                    and int(row['broker_stack_mapped_bytes']) == int(row['broker_stack_unmapped_bytes'])
                    for row in (before, after)), 'rust-worker-guarded-stack-retirement')
    return {'reusableStores': roots, 'peakSums': peaks, 'refusedRoots': refused,
            'guardedStacks': {'mappings': maps, 'mappedBytes': mapped, 'unmappedBytes': mapped}}


def compare_workers(programme):
    """The same signed component calls both ordinary pools and the plain greeting."""
    costs = {row['activation']: row['cost'] for row in programme}
    plain = costs['after-error']['peakSums']
    require(plain['native_owners'] == 1 and plain['executors'] == 0 and plain['timers'] == 0,
            'rust-plain-greeting-started-worker')
    for key in ('pools-cold', 'pools-hot', 'pools-after-error'):
        pools = costs[key]['peakSums']
        require(pools['native_owners'] > plain['native_owners'] and pools['executors'] == 2,
                'rust-default-pools-not-observed')
    # The conservative total-start check precedes the live reservation
    # attempt. Its WouldBlock is checked in the typed application result.
    bounded = costs['sequential-bounded-starts']['peakSums']['native_owners']
    fresh = costs['sequential-fresh-starts']['peakSums']['native_owners']
    require(bounded == fresh > plain['native_owners'], 'rust-worker-start-peak-not-restored')


def configure(settings, service, providers, imports):
    table = settings['providers']
    require(len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and table['activationRuntime']['nativeThreads'] and 'scalarAliases' not in table
            and len(settings['credentials']) == 1, 'rust-thread-original-tenant-cell')
    settings['credentials'].append(credential())
    table['maximumSessionsPerTenant'] = 1
    table['scalarAliases'] = []
    for capability, (name, _, _, _) in providers.items():
        alias = name + '-foreign'
        source = 'activationRuntime' if capability in imports[:2] else 'clockMonotonic'
        table['scalarAliases'].append({'source': table[source]['identity']['id'],
            **({'nativeThreadsOnly': True} if capability == imports[1] else {}),
            'identity': {'tenant': 'foreign', 'service': 'foreign-runtime', 'id': alias, 'epoch': 1}})
        table['bindings'].append({'name': alias, 'tenant': 'foreign', 'consumerService': service,
            'providerService': 'foreign-runtime', 'contract': capability, 'providerBinding': alias + '-installed'})


def scoped(client, source, service, tenant):
    manifest = read_json(source / 'deployment.json')
    require(tenant in resource_tenant_node.TENANTS and manifest['metadata'].get('tenant') is None
            and manifest['spec']['service'] == service and manifest['spec']['grants'] == [],
            'rust-thread-original-neutral-deployment')
    manifest['metadata'].update(tenant=tenant, name='workers-' + tenant)
    path = client.directory / 'worker-deployment.json'
    write_json(path, manifest)
    return path


def publish(client, node, work, output, source, component, primary, install, native):
    release = read_json(source.parent / 'release-set.json')
    require(release['trust'] == 'isolated-neutral-resource-two-tenant-test-only'
            and release['tenants'] == ['examples', 'foreign'] and release['packagingOnly'] is True
            and release['componentCompilationPerformed'] is False, 'rust-thread-neutral-package')
    other = client_for_foreign(client, node, work / 'foreign', output / 'foreign-controls')
    response = other.call('release', 'publish-package', source / 'package', '--evidence',
                          source / 'evidence/index.json', '--operation-id', 'workers-foreign-publish',
                          '--expected-generation', '0')
    publication = response['data']['operation']['publication']['id']
    require(response['outcomeKnown'] and publication != primary['publication']
            and response['data']['release']['digest'] == component['sha256'], 'rust-thread-distinct-publications')
    path = scoped(other, source, primary['service'], 'foreign')
    target = deploy(other, path, publication)
    grants = install(other, node, target, tenant='foreign', subject=resource_tenant_node.SUBJECTS['foreign'])
    narrowed = [row for row in grants if row['capability'] != native]
    require(len(narrowed) == 2, 'rust-thread-foreign-native-grant')
    target = deploy(other, path, publication, generation=str(target['generation']), grants=narrowed)
    denied = call(other, target, 'greeting', 'greet', ['handoff'], 'worker-no-native-start')
    resource_tenant_node.require_denied_before_guest(denied)
    target = deploy(other, path, publication, generation=str(target['generation']), grants=grants)
    return other, target, {'examples': primary['publication'], 'foreign': publication,
        'withoutNativeStart': {'code': denied['response']['error']['code'],
                               'consumption': denied['response']['data']['consumption']}}


def _occupied(client, process, probe, argument):
    deadline = min(client.deadline, time.monotonic() + 2)
    for _ in range(32):
        require(not process.owner.exited() and time.monotonic() < deadline, 'rust-worker-active-window')
        inventory = client.call('node', 'get', NODE_ID)['data']['inventory']
        cell, = inventory['cellCapacity']
        if cell['active'] == 1 and cell['available'] == 0:
            # Use a second observation during the timed rendezvous. Sampling
            # the first allocated cell alone could measure instantiation.
            time.sleep(0.15)
            active = sample(client, probe, 'during-' + argument, 2, active=True)
            require(not process.owner.exited() and active['os']['metrics']['rssBytes'] > 0,
                    'rust-worker-active-residency')
            return active
        time.sleep(0.01)
    raise ValueError('rust-worker-active-observation-bound')


def _pressure(client, process, other, foreign, revision, stack):
    # Establish cell saturation before testing admission. Racing all callers
    # and the inventory read also saturates the independent control transport.
    deadline = min(client.deadline, time.monotonic() + 1)

    def launch(index):
        peer = start_call(other, foreign, 'greeting', 'greet', ['handoff'], f'foreign-pressure-{index}')
        stack.callback(peer.close)
        return peer

    def occupied():
        require(not process.owner.exited() and time.monotonic() < deadline, 'rust-worker-pressure-window')

    def collect(peer, queued):
        row = finish_call(other, peer)
        response = row['response']
        write_json(client.evidence.parent / ('invocation-' + row['activation'] + '.json'), row)
        require(row['processReaped'] and response['outcomeKnown'] and response['requestDispatched'],
                'rust-worker-pressure-outcome')
        if queued:
            require(row['exitCode'] == 0 and response['data']['resolvedRevision'] == revision
                    and row['decoded'] == [{'ok': 'root=71, worker=93, initial=0'}],
                    'rust-worker-queued-tenant-local')
            outcome = 'fresh-worker'
        else:
            require(row['exitCode'] == 4 and response['error']['code'] == 'resource-exhausted'
                    and row['decoded'] is None, 'rust-worker-full-cell-outcome')
            outcome = 'resource-exhausted'
        return {'activation': row['activation'], 'outcome': outcome,
                'finishedWhileOccupied': not queued, 'elapsedNanos': row['elapsedNanos']}

    queued = [launch(0), launch(1)]
    for _ in range(32):
        occupied()
        cell, = client.call('node', 'get', NODE_ID)['data']['inventory']['cellCapacity']
        if cell['queueDepth'] == cell['queueCapacity'] == 2:
            break
        time.sleep(0.01)
    require(cell['active'] == 1 and cell['available'] == 0
            and cell['queueDepth'] == cell['queueCapacity'] == 2, 'rust-worker-occupied-queue')
    refused = []
    for index in (2, 3):
        occupied()
        peer = launch(index)
        while not peer.owner.exited():
            occupied()
            time.sleep(0.01)
        refused.append(collect(peer, False))
        occupied()
        require(all(not admitted.owner.exited() for admitted in queued), 'rust-worker-queue-held')
    outcomes = [collect(peer, True) for peer in queued] + refused
    return {'occupiedCell': cell, 'foreignCalls': outcomes}


def while_parked(client, target, probe, argument, secondary, revision):
    with ExitStack() as stack:
        process = start_call(client, target, 'greeting', 'greet', [argument], argument)
        stack.callback(process.close)
        active = _occupied(client, process, probe, argument)
        usage = client.call('capability', 'list', '--deployment', target['name'], '--include-node-usage')['data']
        counters = usage['nodeUsage']['counters']
        runtime = {name: int(count) for name, count in counters.items() if name.startswith('runtime_')}
        require(not process.owner.exited() and runtime['runtime_roots'] == 1
                and runtime['runtime_native_owners'] > 0
                and usage['tenantUsage']['counters']['occupied_session_slots'] == '1',
                'rust-worker-occupied-runtime')
        tenant = usage['tenantUsage']['counters']
        peaks = {key: int(tenant[key + '_max_root_peak']) for key in runtime if key != 'runtime_roots'}
        require(tenant['runtime_roots'] == '1' and int(tenant['runtime_native_owners']) > 0
                and all(int(tenant[key]) <= peak <= 8192 for key, peak in peaks.items()),
                'rust-worker-tenant-reservations')
        refused = {key: int(tenant[key + '_refused_roots']) for key in peaks}
        require(all(count in (0, 1) for count in refused.values()), 'rust-worker-tenant-refusal-count')
        held_slots = int(counters['broker_reusable_session_slots'])
        require(held_slots + 1 == int(counters['broker_session_limit']), 'rust-worker-occupied-node-slot')
        measurement = {'active': active, 'runtime': runtime, 'tenantRootPeaks': peaks, 'tenantRefusedRoots': refused}
        live = int(counters['broker_stack_maps']) - int(counters['broker_stack_unmaps'])
        mapped = int(counters['broker_stack_mapped_bytes']) - int(counters['broker_stack_unmapped_bytes'])
        require(live > 0 and mapped > 0, 'rust-worker-no-live-stack-during-park')
        measurement['guardedStacks'] = {'liveMappings': live, 'liveMappedBytes': mapped}
        if argument == 'park-held':
            measurement['pressure'] = _pressure(client, process, *secondary, revision, stack)
        row = finish_call(client, process)
        settled = resource_tenant_node.provider_idle(client, target)['counters']
        cleanup = {key: int(settled['broker_store_' + key + '_reports'])
                        - int(counters['broker_store_' + key + '_reports'])
                   for key in ('reuse', 'quarantine')}
        # Two queued calls enter the Store after the parked caller. The two
        # capacity refusals never enter it and must not report cleanup.
        require(cleanup == {'reuse': 3 if argument == 'park-held' else 1, 'quarantine': 0}
                and settled['runtime_roots'] == '0', 'rust-worker-post-store-decisions')
        measurement['storeCleanupReports'] = cleanup
        available = int(settled['broker_reusable_session_slots'])
        require(available == int(settled['broker_session_limit']) == held_slots + 1,
                'rust-worker-post-store-capacity')
        measurement['reusableSessionSlots'] = {'parked': held_slots, 'retired': available}
        return row, measurement
