"""Measure one signed socket client's cold, parked and retired node and provider costs."""
import select
import socket
import time

from tools.phase2_operator_process import require
from tools.rust_capsule_node import call, finish_call, start_call
from tools.stream_reachability_drain import capability_usage, node_usage
from tools.sdk_runtime_costs import held_session, snapshot


# These live byte and handle counters belong to the installed node's existing ledgers.
# The operating system independently observes resident and shared memory.
STREAM_OWNERS = ("stream_owners", "stream_connections", "stream_pending_operations", "stream_retained_chunks")
IO_CAPACITY = ("io_buffers", "io_metadata_bytes", "io_staged_bytes", "broker_buffer_bytes")
COUNTERS = (*STREAM_OWNERS, *IO_CAPACITY, "stream_maintenance_owners", "io_result_bytes",
            "broker_metadata_bytes", "pool_metadata_bytes")


def stream_state(usage, expected):
    require(not usage["unavailable"], "stream-memory-provider-counters")
    counters = usage["counters"]
    return (int(usage["streamWaitingReads"]) == expected
            and int(usage["streamQuarantinedConnections"]) == 0
            and all(int(counters[key]) == expected for key in STREAM_OWNERS)
            and all(int(counters[key]) > 0 if expected else int(counters[key]) == 0 for key in IO_CAPACITY))


def observe(probe, client, target, phase, expected, *, before=None):
    if before is None:
        before = node_usage(client, target)
    require(stream_state(before, expected), "stream-memory-before-" + phase)
    sample = probe.sample(root_residency=True)
    observation = capability_usage(client, target)
    after = observation["nodeUsage"]
    require(stream_state(after, expected), "stream-memory-after-" + phase)
    available = int(after["streamAvailableConnectionSlots"])
    require(available == int(before["streamAvailableConnectionSlots"]), "stream-capacity-changed-" + phase)
    root = next(row for row in sample["processTree"] if row["processId"] == probe.pid)
    require(root["rssBytes"] > 0 and root["highWaterRssBytes"] >= root["rssBytes"],
            "stream-memory-real-node")
    memory = {"sessionMemory": held_session(observation)} if expected else {}
    return {**memory, "phase": phase, "node": sample["identity"], "beginNanos": sample["beganMonotonicNanos"],
            "endNanos": sample["finishedMonotonicNanos"], "rootRssBytes": root["rssBytes"],
            "rootHighWaterRssBytes": root["highWaterRssBytes"], "rootRollup": root["residency"],
            "threads": root["threads"], "processGroup": sample["metrics"],
            "availableConnectionSlots": available, "runtimeCounters": snapshot(after),
            "waitingReads": int(after["streamWaitingReads"]), "quarantined": int(after["streamQuarantinedConnections"]),
            "counters": {key: int(after["counters"][key]) for key in COUNTERS}}


def capacity_refusal(result, revision, usage, *, available=0):
    response = result["response"]
    require(result["processReaped"] and result["exitCode"] == 0 and response["outcomeKnown"]
            and result["decoded"] == [False] and result["decoded"][0] is False
            and response["data"]["resolvedRevision"] == revision, "stream-capacity-library-refusal")
    require(stream_state(usage, 1) and usage.get("streamAvailableConnectionSlots") == str(available),
            "stream-capacity-original-owners")
    consumption = response["data"]["consumption"]
    require(int(consumption["outboundRequests"]) == 0 and int(consumption["cpuFuel"]) > 0,
            "stream-capacity-pre-dispatch")
    return {"activation": result["activation"], "reachable": False, "peerContacts": 0,
            "elapsedNanos": result["elapsedNanos"], "consumption": consumption,
            "availableConnectionSlots": int(usage["streamAvailableConnectionSlots"]),
            "counters": {key: int(usage["counters"][key]) for key in (*STREAM_OWNERS, *IO_CAPACITY)}}


def refused_call(client, target, template, listener, revision, label, *, available=0):
    result = call(client, target, template, "reachable", [listener.getsockname()[1]], label)
    require(not select.select([listener], [], [], 0)[0], "stream-capacity-unexpected-dial")
    return capacity_refusal(result, revision, node_usage(client, target), available=available)


def wait_for_read(client, target, process, until):
    lost = 0
    for _ in range(64):
        require(time.monotonic() < until and not process.owner.exited(), "stream-memory-pending-read")
        client.cancellation.check()
        usage = node_usage(client, target, sampling=True)
        if usage is None:
            lost += 1
            require(lost <= 2, "stream-memory-usage-transport")
        elif stream_state(usage, 1):
            return lost, usage
        time.sleep(0.005)
    require(False, "stream-memory-pending-read")


def parked_call(probe, client, target, template, listener, idle_seconds, revision, attempt):
    port = listener.getsockname()[1]
    process = start_call(client, target, template, "reachable", [port], f"stream-memory-parked-{attempt}")
    try:
        listener.settimeout(min(60, client.deadline - time.monotonic()))
        with listener.accept()[0] as peer:
            peer.settimeout(idle_seconds)
            require(peer.recv(1) == b"", "stream-memory-local-half-close")
            until = min(client.deadline, time.monotonic() + idle_seconds)
            lost, usage = wait_for_read(client, target, process, until)
            parked = observe(probe, client, target, "parked", 1, before=usage)
            parked["unavailableUsageSamples"] = lost
            refused = refused_call(client, target, template, listener, revision, f"stream-capacity-refused-{attempt}")
            require(not process.owner.exited() and time.monotonic() < until, "stream-memory-original-read")
            peer.shutdown(socket.SHUT_WR)
        result = finish_call(client, process)
    finally:
        process.close()
    data = result["response"]["data"]
    consumption = data["consumption"]
    require(result["processReaped"] and result["exitCode"] == 0 and result["response"]["outcomeKnown"]
            and result["decoded"] == [True] and result["decoded"][0] is True and data["resolvedRevision"] == revision
            and int(consumption["outboundRequests"]) == 1 and int(consumption["peakMemoryBytes"]) > 0
            and int(consumption["cpuFuel"]) > 0, "stream-memory-original-signed-result")
    retired = observe(probe, client, target, "retired", 0)
    return parked, retired, {"activation": result["activation"], "resolvedRevision": revision,
                             "peerContacts": 1, "reachable": True, "consumption": consumption}, refused
