"""Observe an installed client's original peer and the resident memory of its owned node."""
from threading import Event
import time

from tools.phase2_operator_process import require
from tools.rust_capsule_node import finish_call, start_call
from tools.sdk_runtime_costs import snapshot
from tools.stream_reachability_drain import node_usage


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
    def __init__(self):
        self.request_received = Event()
        self.release = Event()

    def hold_reply(self):
        self.request_received.set()
        require(self.release.wait(5), 'sdk-client-response-not-released')


def stream_counts(client, target):
    value = node_usage(client, target)
    require(not value['unavailable'], 'sdk-client-stream-usage-unavailable')
    counters = value['counters']
    return snapshot(value), {'connections': int(counters['stream_connections']),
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


def connected_sample(probe, client, target, process, deadline):
    # The controller holds the peer response until both provider reads and the OS scan finish.
    while not process.owner.exited() and time.monotonic() < deadline:
        _, before = stream_counts(client, target)
        if before['connections'] == before['pendingOperations'] == 1 and before['quarantined'] == 0:
            tree = process_metrics(probe)
            runtime, after = stream_counts(client, target)
            if (after['connections'] == after['pendingOperations'] == 1 and after['quarantined'] == 0
                    and min(before['owners'], after['owners']) > 0 and not process.owner.exited()):
                return {'pendingRead': {**tree, 'runtimeCounters': runtime}, 'connections': 1, 'pendingOperations': 1,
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
        held = connected_sample(probe, client, target, process, until)
        gate.release.set()
        result = finish_call(client, process)
        return result, {'before': before, **held, 'after': idle_sample(probe, client, target), 'requestReceived': True}
    finally:
        gate.release.set()
        process.close()
