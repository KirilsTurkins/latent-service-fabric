"""Observe a protected drain on the published client while its original TCP read is pending."""
import os
import signal
import time

from tools.outbound_stream_operator import CAPABILITY, PROFILE
from tools.phase2_operator_process import read_json, require, write_json
from tools.phase2_operator_scenario import NODE_ID
from tools.rust_capsule_node import call, finish_call, start_call


def wait_after_stop(client, config):
    # The enforced authority persists this upper bound on its next valid startup.
    authority = read_json(config)["supplyChain"]
    seconds = authority["clockLeaseSeconds"]
    require(authority["mode"] == "enforced" and type(seconds) is int and 1 <= seconds <= 5,
            "stream-drain-restart-clock-lease")
    ready = time.monotonic() + seconds
    require(ready < client.deadline, "stream-drain-restart-deadline")
    while (remaining := ready - time.monotonic()) > 0:
        client.cancellation.check()
        time.sleep(min(0.025, remaining))


def capability_usage(client, target, *, sampling=False):
    response = client.call("capability", "list", "--deployment", target["name"], "--provider", PROFILE,
                           "--contract-prefix", CAPABILITY, "--include-node-usage", "--page-size", "1",
                           **({"codes": (0, 5)} if sampling else {}))
    if sampling and response["category"] == "transport-failure":
        return None
    return response["data"]


def node_usage(client, target, *, sampling=False):
    observed = capability_usage(client, target, sampling=sampling)
    return observed["nodeUsage"] if observed else None


class PendingReadSampler:
    """Observe one already running call. The caller owns the original deadline and peer gate."""
    def __init__(self):
        self.lost = 0

    def sample(self, client, target):
        client.cancellation.check()
        observed = capability_usage(client, target, sampling=True)
        if observed is None:
            self.lost += 1
            require(self.lost <= 2, "stream-memory-usage-transport")
        return observed


def tenant_sessions(observed, occupied):
    tenant = observed["tenantUsage"]
    counters = tenant["counters"]
    node = observed["nodeUsage"]["counters"]
    limit = int(node["broker_session_limit"])
    reusable = int(node["broker_reusable_session_slots"])
    require(not tenant["unavailable"] and counters["session_limit"] == "2"
            and int(counters["occupied_session_slots"]) == occupied
            and int(counters["sessions"]) == occupied
            and node["broker_tenant_session_refusals"] == "0"
            and limit == 128 and reusable == limit - occupied,
            "stream-tenant-session-occupancy")
    return {"limit": 2, "occupied": occupied, "brokerRefusals": 0,
            "nodeLimit": limit, "reusableNodeSlots": reusable}


def start_journal(client, accepted_since=None):
    args = ("audit", "query", "--scope", "tenant", "--page-size", "128")
    if accepted_since is not None:
        args += ("--from-unix-millis", accepted_since)
    return args, client.call(*args)["data"]


def read_journal(client, process, record_limit, deadline, *, first_page=None):
    attempts, outcomes = [], []
    token = snapshot = None
    seen_tokens = set()
    scanned = 0
    while time.monotonic() < deadline:
        if token is None:
            args, page = first_page if first_page is not None else start_journal(client)
        else:
            page = client.call(*args, "--page-token", token)["data"]
        coverage = page["coverage"]
        floor, high = int(coverage["retainedFloor"]), int(coverage["highWatermark"])
        current = (coverage["epoch"], floor, high)
        if snapshot is None:
            snapshot = current
        # The cursor fixes the last sequence. Even pages containing no matching
        # records must consume part of this finite, configured retention range.
        span = high - floor + 1
        count = int(coverage["scanned"])
        require(current == snapshot and floor >= 1 and 0 <= span <= record_limit
                and len(page["records"]) <= count <= span - scanned, "stream-drain-audit-coverage")
        scanned += count
        for record in page["records"]:
            payload = record["data"]
            value = payload.get("attempt") or payload.get("outcome") or {}
            identity = (value.get("identities") or {}).get("capability") or {}
            if (identity.get("rootActivation"), identity.get("capability"), identity.get("operation")) != (
                    process.authoring_activation, CAPABILITY, "read"):
                continue
            if "attempt" in payload:
                attempts.append((record["sequence"], record["acceptedAtUnixMillis"]))
            if "outcome" in payload:
                outcomes.append((value["attemptSequence"], value["result"], value["reason"]))
        require(len(attempts) <= 1 and len(outcomes) <= 1, "stream-drain-duplicate-read-record")
        following = page["page"]["nextPageToken"]
        if following is None:
            require(scanned == span and coverage["stop"] == "AUDIT_PAGE_STOP_END", "stream-drain-audit-incomplete")
            return attempts, outcomes
        require(isinstance(following, str) and 0 < len(following) <= 256 and following not in seen_tokens
                and count > 0 and scanned < span
                and coverage["stop"] in ("AUDIT_PAGE_STOP_RECORD_LIMIT", "AUDIT_PAGE_STOP_BYTE_LIMIT",
                                         "AUDIT_PAGE_STOP_SCAN_LIMIT"), "stream-drain-audit-cursor")
        seen_tokens.add(following)
        token = following
    raise ValueError("stream-drain-audit-deadline")


def settled_read(client, process, record_limit, pending, frozen, output):
    sequence, accepted_at = pending
    floor = frozen["retainedFloor"]
    checked_through = int(frozen["highWatermark"])
    attempts, outcomes = [pending], []
    snapshots = 0
    try:
        while time.monotonic() < client.deadline:
            client.cancellation.check()
            # Use the node's durable acceptance time as an inclusive search
            # hint. An advancing journal with no match gets an unfiltered pass
            # as well, so a backward wall-clock adjustment cannot hide a result.
            for since in (accepted_at, None):
                first = start_journal(client, since)
                coverage = first[1]["coverage"]
                high = int(coverage["highWatermark"])
                require(coverage["epoch"] == frozen["epoch"] and coverage["retainedFloor"] == floor
                        and high >= checked_through, "stream-drain-original-journal")
                if high == checked_through:
                    break
                attempts, outcomes = read_journal(client, process, record_limit, client.deadline, first_page=first)
                snapshots += 1
                require(attempts == [pending], "stream-drain-original-read-attempt")
                if outcomes:
                    require(outcomes == [(sequence, "AUDIT_OPERATION_RESULT_UNKNOWN", "mutation-uncertain")],
                            "stream-drain-original-read-outcome")
                    return outcomes[0]
                if since is None:
                    checked_through = high
            # Dropping the call can enqueue its terminal audit record. A frozen
            # snapshot cannot acquire that record after the writer appends it.
            time.sleep(min(0.05, max(0, client.deadline - time.monotonic())))
        raise ValueError("stream-drain-read-outcome-deadline")
    finally:
        write_json(output / "operator-drain-audit.json", {
            "activation": process.authoring_activation, "expectedReadAttempt": sequence,
            "completeSnapshots": snapshots, "readAttempts": [attempt for attempt, _ in attempts],
            "readOutcomes": [{"attempt": attempt, "result": result, "reason": reason}
                             for attempt, result, reason in outcomes],
        })


def snapshot_pending_stream(client, reader, target, process, until):
    # Only the read-only status poll may lose a response. Keep the same
    # activation, peer and absolute deadline. Freeze the journal exactly once.
    sampler = PendingReadSampler()
    while time.monotonic() < until and not process.owner.exited():
        observation = sampler.sample(client, target)
        if observation is None:
            time.sleep(0.005)
            continue
        usage = observation["nodeUsage"]
        counters = usage["counters"]
        if (not usage["unavailable"] and usage.get("streamWaitingReads") == "1"
                and all(int(counters["stream_" + key]) == 1 for key in ("owners", "connections", "pending_operations"))):
            # The first page freezes the journal before the signal. Reading its
            # remaining pages must not consume the held socket's idle timeout.
            first = start_journal(reader)
            require(int(counters["stream_stopped"]) == 0 and int(usage["streamQuarantinedConnections"]) == 0
                    and not process.owner.exited() and time.monotonic() < until, "stream-drain-original-owner")
            return first, usage, tenant_sessions(observation, 1), sampler.lost
        time.sleep(0.005)
    raise ValueError("stream-drain-pending-read-deadline")


def confirmed_control(event, provider):
    require(event["schemaVersion"] == "latent.standalone.status.v1" and event["event"] == "stream-control"
            and event["nodeId"] == NODE_ID and event["operationResult"] == "observed" and event["failureCode"] is None,
            "stream-drain-control-event")
    control = event["control"]
    stream = control["stream"]
    epoch = int(provider["configurationEpoch"])
    require(control["operation"] == "drain" and control["outcome"] == "retirement-unconfirmed"
            and control["configuredGeneration"] == control["installedBindingGeneration"] == epoch
            and control["executionPermission"] is False and control["bindingPublicationPending"] is False
            and control["failureCode"] is None and stream["configurationEpoch"] == epoch
            and stream["configurationDigest"] == provider["configurationDigest"] and stream["stopped"]
            and stream["currentGenerationRetired"] and stream["usage"]["owners"] == 0, "stream-drain-status")
    return stream


def capacity_totals(stream, refusals):
    expected = {"maximumConnections": 1, "maximumConnectionsPerActivation": 1,
                "peakOccupiedConnectionSlots": 1, "connectionCapacityRefusals": len(refusals),
                "occupiedConnectionSlots": 0, "availableConnectionSlots": 0,
                "retiredConnectionSlots": 0, "quarantinedConnections": 0}
    require(len(refusals) == 2 and len({row["activation"] for row in refusals}) == 2
            and all(type(stream.get(k)) is int and stream[k] == v for k, v in expected.items()),
            "stream-capacity-registry")
    return {k: stream[k] for k in expected}


def drain_after_recovery(client, node, provider, refusals):
    require(not node.closed and not node.owner.exited(), "stream-capacity-original-node")
    os.kill(node.owner.process.pid, signal.SIGUSR2)
    event = node.line(min(client.deadline, time.monotonic() + 35))
    stream = confirmed_control(event, provider)
    return {"configurationEpoch": stream["configurationEpoch"], "outcome": event["control"]["outcome"],
            **capacity_totals(stream, refusals)}


def drain_pending_read(client, reader, node, config, provider, target, template, listener, output, revision):
    from tools.stream_reachability_memory import refused_call
    port = listener.getsockname()[1]
    settings = read_json(config)
    record_limit = settings["audit"]["records"]
    idle = settings["providers"]["outboundStreams"]["configuration"]["limits"]["idleTimeoutMillis"] / 1000
    process = start_call(client, target, template, "reachable", [port], "stream-example-drain-held")
    try:
        listener.settimeout(min(60, client.deadline - time.monotonic()))
        with listener.accept()[0] as connection:
            connection.settimeout(idle)
            require(connection.recv(1) == b"", "stream-drain-original-guest-half-close")
            opened = time.monotonic()
            first, before, sessions, lost = snapshot_pending_stream(
                client, reader, target, process, min(client.deadline, opened + idle))
            require(before["streamAvailableConnectionSlots"] == "1", "stream-tenant-spare-slot")
            refused = refused_call(client, target, template, listener, revision, "stream-tenant-refused", available=1)
            require(not node.closed and not node.owner.exited(), "stream-drain-original-node")
            os.kill(node.owner.process.pid, signal.SIGUSR2)
            elapsed = time.monotonic() - opened
            require(elapsed < idle, "stream-drain-signal-before-timeout")
            event = node.line(min(client.deadline, time.monotonic() + 35))
            held = finish_call(client, process)
    finally:
        process.close()
    registry = confirmed_control(event, provider)
    epoch = registry["configurationEpoch"]
    require(registry["maximumConnections"] == 2 and registry["maximumConnectionsPerTenant"] == 1
            and registry["peakOccupiedConnectionSlots"] == registry["tenantConnectionRefusals"] == 1
            and registry["connectionCapacityRefusals"] == 0 and refused["activation"] != held["activation"],
            "stream-tenant-refusal-before-drain")
    pending, prior_outcomes = read_journal(reader, process, record_limit, client.deadline, first_page=first)
    require(len(pending) == 1 and not prior_outcomes, "stream-drain-original-read-not-pending")
    sequence, _ = pending[0]
    _, read_result, read_reason = settled_read(reader, process, record_limit, pending[0], first[1]["coverage"], output)
    charged = held["response"]["data"]["consumption"]
    require(held["processReaped"] and held["response"]["outcomeKnown"] and held["exitCode"] == 4
            and held["decoded"] is None and held["response"]["error"]["code"] == "guest-trap"
            and int(charged["outboundRequests"]) == 1 and int(charged["cpuFuel"]) > 0, "stream-drain-original-activation")
    stopped = call(client, target, template, "reachable", [port], "stream-example-drain-stopped")
    denied = stopped["response"]["data"]["consumption"]
    require(stopped["processReaped"] and stopped["response"]["outcomeKnown"] and stopped["exitCode"] == 4
            and stopped["response"]["error"]["code"] == "permission-denied"
            and all(int(denied[key]) == 0 for key in ("outboundRequests", "cpuFuel", "peakMemoryBytes")),
            "stream-drain-refused-before-entry")
    observation = capability_usage(client, target)
    after = observation["nodeUsage"]
    counters = after["counters"]
    require(all(int(counters["stream_" + key]) == value for key, value in {
        "connection_limit": 2, "occupied_slots": 0, "retired_slots": 0,
        "peak_slots": 1, "tenant_refusals": 1, "capacity_refusals": 0,
    }.items()), "stream-drain-retained-admission-counters")
    require(not after["unavailable"] and after.get("streamWaitingReads") == "0"
            and after.get("streamAvailableConnectionSlots") == "0"
            and int(counters["stream_configuration_epoch"]) == epoch
            and counters.get("stream_tracked_owners_drained") == "1"
            and int(counters["stream_stopped"]) == 1 and int(after["streamQuarantinedConnections"]) == 0
            and all(int(counters["stream_" + key]) == 0 for key in
                    ("owners", "connections", "pending_operations", "retained_chunks", "maintenance_owners")),
            "stream-drain-physical-retirement")
    row = {"readAttempt": sequence, "readOutcome": read_result, "readReason": read_reason,
           "tenantRefusal": refused, "lostStatusSamples": lost,
           "tenantSessions": {"held": sessions, "retired": tenant_sessions(observation, 0)},
           "held": {"activation": held["activation"], "error": "guest-trap", "consumption": charged},
           "stopped": {"activation": stopped["activation"], "error": "permission-denied", "consumption": denied},
           "usageBefore": before, "control": event, "usageAfter": after, "signalMillisAfterHalfClose": round(elapsed * 1000, 2)}
    write_json(output / "operator-drain.json", row)
    return row
