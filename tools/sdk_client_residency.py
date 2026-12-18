"""Observe an installed client's original peer and the resident memory of its owned node."""
from threading import Event
import time

from tools.phase2_operator_process import require
from tools.rust_capsule_node import finish_call, start_call
from tools.sdk_runtime_costs import held_session, snapshot
from tools.stream_reachability_drain import PendingReadSampler, capability_usage


def process_metrics(probe):
    observed = probe.sample(root_residency=True)
    values = observed['metrics']
    names = ('rssBytes', 'highWaterRssBytes', 'threads', 'handles', 'tcpConnections', 'processes')
    require(observed['treeComplete'] and all(type(values[key]) is int for key in names)
            and values['rssBytes'] > 0 and values['threads'] > 0, 'sdk-socket-observed-node-process-tree')
    root = next(row for row in observed['processTree'] if row['processId'] == probe.pid)
    return {**{key: values[key] for key in names}, 'node': observed['identity'],
            'beganMonotonicNanos': observed['beganMonotonicNanos'],
            'finishedMonotonicNanos': observed['finishedMonotonicNanos'], 'rootRssBytes': root['rssBytes'],
            'rootHighWaterRssBytes': root['highWaterRssBytes'], 'rootRollup': root['residency']}


class ReplyGate:
    def __init__(self, *, prefix_bytes=None):
        self.prefix_bytes = prefix_bytes
        self.request_received = Event()
        self.release = Event()

    def hold_reply(self):
        self.request_received.set()
        require(self.release.wait(5), 'sdk-client-response-not-released')


def stream_counts(client, target, *, prefix_bytes=None, sampler=None):
    usage = capability_usage(client, target) if sampler is None else sampler.sample(client, target)
    if usage is None:
        return None, None
    value = usage['nodeUsage']
    require(not value['unavailable'], 'sdk-client-stream-usage-unavailable')
    counters = value['counters']
    held = {}
    if int(counters['stream_connections']) == int(counters['stream_pending_operations']) == 1:
        held['memory'] = held_session(usage)
    if prefix_bytes is not None:
        delivered = int(counters['stream_live_delivered_read_bytes'])
        written = int(counters['stream_live_accepted_write_bytes'])
        require(delivered <= prefix_bytes and written == 0, 'sdk-client-early-protocol-command')
        if delivered != prefix_bytes or 'memory' not in held or 'unavailable' in held['memory']:
            return None, None
        held['parser'] = {'deliveredBytes': delivered, 'writtenBytes': written,
                          'sessionMemory': held['memory']}
    return snapshot(value), {**held, 'connections': int(counters['stream_connections']),
            'owners': int(counters['stream_owners']),
            'pendingOperations': int(counters['stream_pending_operations']),
            'waitingReads': int(value['streamWaitingReads']),
            'quarantined': int(value['streamQuarantinedConnections'])}


def idle_sample(probe, client, target):
    def idle():
        runtime, values = stream_counts(client, target)
        require(not any(values.values()), 'sdk-client-node-has-live-streams')
        return runtime, values
    _, before = idle()
    tree = process_metrics(probe)
    runtime, after = idle()
    return {**tree, 'runtimeCounters': runtime, 'providerBeforeSample': before, 'providerAfterSample': after}


def connected_sample(probe, client, target, process, deadline, *, prefix_bytes=None):
    # The controller holds the peer response until both provider reads and the OS scan finish.
    # A missing second observation invalidates the entire scan. Never join
    # counters across scans, reopen a socket or extend the peer deadline.
    sampler = PendingReadSampler()
    while not process.owner.exited() and time.monotonic() < deadline:
        _, before = stream_counts(client, target, prefix_bytes=prefix_bytes, sampler=sampler)
        if before and before['connections'] == before['pendingOperations'] == 1 and before['quarantined'] == 0:
            tree = process_metrics(probe)
            if process.owner.exited() or time.monotonic() >= deadline:
                break
            runtime, after = stream_counts(client, target, prefix_bytes=prefix_bytes, sampler=sampler)
            if (after and after['connections'] == after['pendingOperations'] == 1 and after['quarantined'] == 0
                    and min(before['owners'], after['owners']) > 0 and not process.owner.exited()
                    and time.monotonic() < deadline):
                parser = {} if prefix_bytes is None else {
                    'parserPrefix': {'before': before.pop('parser'), 'after': after.pop('parser')}}
                before.pop('memory')
                return {**parser, 'pendingRead': {**tree, 'runtimeCounters': runtime,
                        'sessionMemory': after.pop('memory')}, 'connections': 1, 'pendingOperations': 1,
                        'waitingReads': after['waitingReads'], 'providerBeforeSample': before,
                        'providerAfterSample': after}
        client.cancellation.check()
        time.sleep(0.02)
    raise ValueError('sdk-client-original-pending-operation-not-observed')


def measured_read(client, target, argument, key, probe, gate):
    before = idle_sample(probe, client, target)
    process = start_call(client, target, 'greeting', 'greet', [argument], key)
    try:
        until = min(client.deadline, time.monotonic() + 4)
        while not gate.request_received.wait(0.01):
            require(not process.owner.exited() and time.monotonic() < until, 'sdk-client-peer-request')
            client.cancellation.check()
        held = connected_sample(probe, client, target, process, until, prefix_bytes=gate.prefix_bytes)
        gate.release.set()
        result = finish_call(client, process)
        marker = 'requestReceived' if gate.prefix_bytes is None else 'peerAccepted'
        return result, {'before': before, **held, 'after': idle_sample(probe, client, target), marker: True}
    finally:
        gate.release.set()
        process.close()
