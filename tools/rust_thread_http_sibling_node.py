"""Run one signed combined-client witness using existing peer and owner APIs.

The caller must already have built, authenticated, signed, installed and
granted the actual combined component. This code supplies none of those steps.
"""
from pathlib import Path
import time

from tools.phase2_operator_process import WorkflowError, require, write_json
from tools.phase3_resource_profile import ACTIVE_COUNTERS
from tools.rust_capsule_node import finish_call, sample, selected_revision, start_call
from tools.rust_thread_http_sibling_gate import decision
from tools.rust_wasi_http_runtime_node import PHYSICAL, unsigned, usage

EXPECTED = ('thread-http:fresh:waki:200:domain:7:caf\u00e9:first|\u03bb:'
            ':fresh:golem:repeat:200:domain:7:caf\u00e9:first|\u03bb:')


def current(observation, offset):
    require(type(offset) is int and offset >= 0, 'rust-thread-http-peer-offset')
    rows = [row for row in observation['requests'] if row['request'] > offset]
    events = [row for row in observation['events'] if row.get('request', 0) > offset]
    return {**observation, 'requests': rows, 'events': events}


def active_owner(client, probe, target, population=1):
    physical = sample(client, probe, 'rust-thread-http-pending', population, active=True)
    topology = physical['inventory']['topology']
    rows = {row['name']: row for row in topology['entries']}
    require(topology['available'] is True and topology['complete'] is True
            and len(rows) == len(topology['entries'])
            and all(name in rows and unsigned(rows[name]['activeCount']) == 1 for name in PHYSICAL),
            'rust-thread-http-five-physical-owners')
    counters = usage(client, target)
    tenant = counters['tenantUsage']
    require(tenant['scope'] == 'tenant' and tenant['unavailable'] == []
            and all(unsigned(tenant['counters'][name]) >= 1 for name in ('calls', 'sessions'))
            and all(unsigned(counters['nodeUsage']['counters'][name]) >= 1
                    for name in ('broker_calls', 'pool_active_connections', 'pool_running_requests')),
            'rust-thread-http-real-pending-provider-work')
    return {'physical': physical, 'providerUsage': counters}


def decision_with_failure_evidence(observation, gates, output: Path, *, body_released):
    """Retain only the bounded controlled-peer observation if the gate refuses."""
    try:
        return decision(observation, gates, body_released=body_released)
    except WorkflowError:
        try:
            write_json(output / 'rust-thread-http-peer-refusal.json',
                       {'observation': observation, 'bodyReleased': body_released})
        except (OSError, TypeError, ValueError, WorkflowError):
            # A recording failure must not replace the original refusal.
            pass
        raise



def retain_refused_call(client, node, peer, process, output: Path, deadline):
    """Observe the existing call after a refusal without releasing gates or retrying.

    The original guest deadline remains authoritative. Only a bounded terminal
    observation is attempted; its failure cannot replace the causal refusal.
    """
    try:
        deadline = min(deadline, client.deadline, time.monotonic() + 6)
        while not process.owner.exited():
            require(time.monotonic() < deadline, 'rust-thread-http-refusal-observation-deadline')
            process.drain()
            node.drain()
            peer.poll(.005)
        row = finish_call(client, process)
        write_json(output / 'rust-thread-http-terminal.json', row)
    except (OSError, TypeError, ValueError, WorkflowError):
        pass


def check_terminal(row, activation, selected, drain, interruption):
    response = row['response']
    require(row['activation'] == activation and row['processReaped'] is True
            and response['outcomeKnown'] is True and response['requestDispatched'] is True
            and response['data']['resolvedRevision'] == selected, 'rust-thread-http-exact-call')
    if interruption is None:
        require(row['exitCode'] == 0 and row['decoded'] == [{'ok': 'queued' if drain else EXPECTED}],
                'rust-thread-http-exact-ordinary-client-result')
    else:
        code = {'cancel': 'cancelled', 'deadline': 'deadline-exceeded'}[interruption]
        require(row['exitCode'] == 4 and row['decoded'] is None and response['category'] == 'platform-failure'
                and response['error']['code'] == code and response['data']['terminalState'] == code.replace('-', '_'),
                'rust-thread-http-exact-interruption')


def reap_live_stop(client, node, peer, offset, row, pending, selected, activation):
    from tools import go_node_stop_probe as stop
    from tools.phase2_operator_process import stopped_record

    client.node = None
    try:
        completed = node.complete(min(client.deadline, time.monotonic() + 10))
        require(completed.returncode == 0, 'rust-thread-http-live-stop-exit')
    finally:
        node.close()
    stopped = stopped_record(node)
    shutdown = stop.shutdown(stopped)
    terminal = stop.interrupted(row)
    require(row['activation'] == activation and pending is not None, 'rust-thread-http-live-stop-identity')
    for _ in range(64):
        peer.poll(.005)
        if not peer.gates() and peer.observation()['openConnections'] == 0:
            break
    observed = current(peer.observation(), offset)
    require(not peer.gates() and observed['openConnections'] == 0
            and len(observed['requests']) == 2 and observed['acceptedConnections'] == offset + 2
            and all(request['closeReason'] != 'peer-request-deadline' for request in observed['requests']),
            'rust-thread-http-live-stop-peer-retirement')
    return {'status': 'passed', 'selectedRevision': selected, 'activation': activation,
            'pending': pending, 'peer': observed, 'invocation': row, 'nodeShutdown': stopped,
            'terminal': terminal, 'shutdown': shutdown}


def retired_usage(client, target, *, measure):
    # Store recycling can precede release of the final allocation by a worker.
    # Observe the same deployment until its ledger closes. Never replay a call.
    deadline = min(client.deadline, time.monotonic() + 5)
    while True:
        observed = usage(client, target)
        counters = observed['nodeUsage']['counters']
        require(all(unsigned(counters[name]) == 0 for name in ACTIVE_COUNTERS),
                'rust-thread-http-provider-not-retired')
        if not measure:
            return observed
        registered = unsigned(counters.get('broker_memory_registered'))
        released = unsigned(counters.get('broker_memory_released'))
        if released == registered:
            return observed
        require(released < registered and time.monotonic() < deadline,
                'rust-thread-http-pending-memory-release')
        time.sleep(0.025)


def invoke(client, node, target, peer, probe, output: Path, component_digest: str, *, drain=False,
           interruption=None, fresh=False, measure=False, population=1, recovery=None):
    from tools.sdk_runtime_costs import retired_cost
    require(interruption in (None, 'cancel', 'deadline', 'stop') and (interruption is None or drain and not fresh),
            'rust-thread-http-interruption-profile')
    baseline = retired_usage(client, target, measure=True)['nodeUsage']['counters'] if measure else None
    budget = target['budget']
    require(budget['outboundRequests'] == 8 and budget['memoryBytes'] == 16_777_216
            and budget['cpuFuel'] == 1_000_000_000 and budget['wallTimeLimitMillis'] == 5000,
            'rust-thread-http-original-budget')
    require(not peer.gates() and type(component_digest) is str
            and component_digest.startswith('sha256:'), 'rust-thread-http-clean-peer')
    selected = selected_revision(client, target)
    require(selected['releaseDigest'] == component_digest, 'rust-thread-http-exact-signed-component')
    before = peer.observation()
    offset = before['acceptedConnections']
    origin = peer.origin()
    endpoint = f"{origin['scheme']}://{origin['host']}:{origin['port']}"
    prefix = 'thread-drain|' if drain else 'thread-http|'
    label = interruption or ('fresh' if fresh else 'drain' if drain else 'sibling')
    if recovery is not None:
        label = 'foreign-after-' + recovery
    activation = 'rust-thread-http-' + label
    process = start_call(client, target, 'greeting', 'greet', [prefix + endpoint], activation)
    cancellation = None
    body_released = original_released = False
    pending = causal = None
    try:
        deadline = min(client.deadline, time.monotonic() + 125)
        while not process.owner.exited():
            require(time.monotonic() < deadline, 'rust-thread-http-owner-deadline')
            process.drain()
            node.drain()
            peer.poll(.005)
            observed = current(peer.observation(), offset)
            gates = [gate for gate in peer.gates() if gate.request > offset]
            if causal is None and cancellation is None:
                step = decision_with_failure_evidence(observed, gates, output, body_released=body_released)
                if step is not None and step['action'] == 'release-sibling-body':
                    require(not body_released, 'rust-thread-http-duplicate-body-release')
                    pending = {'peer': observed, 'owner': active_owner(client, probe, target, population)}
                    write_json(output / 'rust-thread-http-pending.json', pending)
                    if interruption == 'stop':
                        import signal
                        from tools.installed_smtp_rotation import signal_control
                        signal_control(node, signal.SIGTERM)
                        break
                    if interruption == 'cancel':
                        cancellation = client.call('activation', 'cancel', activation,
                                                   '--reason', 'Both Rust HTTP pools pending')
                        require(cancellation['outcomeKnown'] is True
                                and cancellation['data']['activationId'] == activation
                                and cancellation['data']['disposition'] == 'accepted',
                                'rust-thread-http-cancellation-not-accepted')
                        continue
                    peer.release(step['gate'])
                    body_released = True
                elif step is not None and step['action'] == 'release-original-headers':
                    require(body_released and pending is not None,
                            'rust-thread-http-sibling-without-pending-owner')
                    causal = {key: value for key, value in step.items() if key != 'gate'}
                    causal['peer'] = observed
                    causal['owner'] = active_owner(client, probe, target, population)
                    write_json(output / 'rust-thread-http-sibling-before-release.json', causal)
                    if interruption is None:
                        peer.release(step['gate'])
                        original_released = True
        row = finish_call(client, process)
        write_json(output / 'rust-thread-http-terminal.json', row)
    except WorkflowError:
        retain_refused_call(client, node, peer, process, output, deadline)
        raise
    finally:
        process.close()
    if interruption == 'stop':
        return reap_live_stop(client, node, peer, offset, row, pending, selected, activation)
    require(pending is not None and original_released == (interruption is None)
            and body_released == (interruption != 'cancel') and (causal is not None) == body_released
            and (cancellation is not None) == (interruption == 'cancel'), 'rust-thread-http-release-order')
    check_terminal(row, activation, selected, drain, interruption)
    consumed = row['response']['data']['consumption']
    require(unsigned(consumed['outboundRequests']) == (2 if cancellation else 4)
            and unsigned(consumed['effectCount']) == 0
            and 0 < unsigned(consumed['cpuFuel']) <= budget['cpuFuel']
            and 0 < unsigned(consumed['peakMemoryBytes']) <= budget['memoryBytes'],
            'rust-thread-http-original-budget-consumption')
    for _ in range(64):
        peer.poll(.005)
        if peer.observation()['openConnections'] == 0:
            break
    require(peer.observation()['openConnections'] == 0 and not peer.gates(),
            'rust-thread-http-peer-not-retired')
    retired = sample(client, probe, 'rust-thread-http-retired', population)
    counters = retired_usage(client, target, measure=measure)
    result = {'status': 'passed', 'component': component_digest, 'selectedRevision': selected,
              'invocation': row, 'pending': pending, 'siblingBeforeOriginalRelease': causal,
              'retired': retired, 'providerUsage': counters, 'peer': current(peer.observation(), offset),
              'independentPools': 2, 'applicationYieldInserted': False, 'unjoinedAtReturn': drain}
    if measure:
        result['runtimeCost'] = retired_cost(baseline, counters['nodeUsage']['counters'])
    if interruption is not None:
        result['interruption'] = {'kind': interruption, 'headersReleased': original_released,
                                  'bodyReleased': body_released,
                                  'cancellation': cancellation['data']['disposition'] if cancellation else None}
        require(all(request['closeReason'] != 'peer-request-deadline' for request in result['peer']['requests']),
                'rust-thread-http-peer-watchdog')
    write_json(output / 'rust-thread-http-sibling.json', result)
    return result
