"""Management credential handoff while an installed guest owns its TCP read."""
from __future__ import annotations

import secrets
import socket
import time

from tools.dev_workflow import paths
from tools.dev_workflow.common import encode
from tools.go_standard_http_node import audit_cleanup_ready
from tools.phase2_operator_process import read_json, require
from tools.phase2_operator_scenario import NODE_ID
from tools.rust_capsule_node import finish_call, start_call
from tools.stream_reachability_drain import (
    capability_usage, read_journal, snapshot_pending_stream, start_journal, tenant_sessions,
)


class ManagementHandoff:
    def __init__(self, original_settings):
        settings = read_json(original_settings)
        credentials = settings["credentials"]
        require(len(credentials) == 1 and credentials[0]["tenant"] == "examples"
                and credentials[0]["subject"] == "workflow-operator", "stream-handoff-original-operator")
        self.original_token = secrets.token_urlsafe(32)
        self.replacement_token = secrets.token_urlsafe(32)
        previous = {**credentials[0], "token": self.original_token}
        replacement = {**credentials[0], "token": self.replacement_token}
        self.initial_settings = original_settings.with_name("handoff-overlap.json")
        self.restart_settings = original_settings.with_name("handoff-replacement.json")
        paths.write_new(self.initial_settings, encode({**settings, "credentials": [previous, replacement]}))
        paths.write_new(self.restart_settings, encode({**settings, "credentials": [replacement]}))

    def adopt_during_read(self, client, reader, policy, state, target, template, listener, idle_usage, revision):
        self.original_client = client.config
        profile = read_json(self.original_client)
        require(len(profile["profiles"]) == 1 and profile["profiles"][0]["token"] == self.original_token,
                "stream-handoff-original-client")
        profile["profiles"][0]["token"] = self.replacement_token
        self.replacement_client = self.original_client.with_name("replacement-client.json")
        paths.write_new(self.replacement_client, encode(profile))
        records = [state / name for name in ("operations.json", "stream-policy-receipts.json")]
        before = [path.read_bytes() for path in records]
        port = listener.getsockname()[1]
        settings = read_json(self.initial_settings)
        limits = settings["providers"]["outboundStreams"]["configuration"]["limits"]
        idle = limits["idleTimeoutMillis"] / 1000
        record_limit = settings["audit"]["records"]
        activation = start_call(client, target, template, "reachable", [port], "stream-example-granted")
        try:
            listener.settimeout(min(60, client.deadline - time.monotonic()))
            with listener.accept()[0] as peer:
                peer.settimeout(idle)
                require(peer.recv(1) == b"", "stream-handoff-original-half-close")
                until = min(client.deadline, time.monotonic() + idle)
                first, held, sessions, lost = snapshot_pending_stream(
                    client, reader, target, activation, until)
                started = time.monotonic_ns()
                adopted = policy("adopt-client", "--replacement-client-config", self.replacement_client)
                elapsed = time.monotonic_ns() - started
                require(adopted == {"executionPermission": False,
                                    "outcome": "client-token-adopted-original-grants-retained"}
                        and [path.read_bytes() for path in records] == before, "stream-handoff-preserved-grants")
                client.config = self.replacement_client
                reader.config = client.config
                adopted_usage = capability_usage(client, target)
                still_held = adopted_usage["nodeUsage"]
                after_adoption = tenant_sessions(adopted_usage, 1)
                require(not still_held["unavailable"] and still_held["streamWaitingReads"] == "1"
                        and not activation.owner.exited()
                        and all(still_held["counters"]["stream_" + key] == held["counters"]["stream_" + key] == "1"
                                for key in ("owners", "connections", "pending_operations")),
                        "stream-handoff-continuous-physical-owner")
                peer.shutdown(socket.SHUT_WR)
            result = finish_call(client, activation)
        finally:
            activation.close()
        pending, earlier = read_journal(reader, activation, record_limit, client.deadline, first_page=first)
        require(len(pending) == 1 and not earlier, "stream-handoff-original-read-pending")
        audit_cleanup_ready(client, expected_unknown_outcomes=0)
        final_page = start_journal(reader)
        initial_coverage, final_coverage = first[1]["coverage"], final_page[1]["coverage"]
        require(final_coverage["epoch"] == initial_coverage["epoch"]
                and final_coverage["retainedFloor"] == initial_coverage["retainedFloor"]
                and int(final_coverage["highWatermark"]) > int(initial_coverage["highWatermark"]),
                "stream-handoff-original-journal")
        attempts, outcomes = read_journal(reader, activation, record_limit, client.deadline, first_page=final_page)
        require(attempts == pending and len(outcomes) == 1 and outcomes[0][:2] == (
            pending[0][0], "AUDIT_OPERATION_RESULT_COMMITTED"), "stream-handoff-completed-original-read")
        # The installed provider owns its bounded maintenance worker while it
        # accepts connections. Draining the provider retires that owner separately.
        idle_maintenance = idle_usage["counters"]["stream_maintenance_owners"]
        started_maintenance = held["counters"]["stream_maintenance_owners"]
        require(idle_maintenance in ("0", "1") and started_maintenance in ("0", "1")
                and int(idle_maintenance) <= int(started_maintenance), "stream-handoff-provider-worker-bound")
        until = min(client.deadline, time.monotonic() + 5)
        while True:
            observation = capability_usage(client, target)
            usage = observation["nodeUsage"]
            counters = usage["counters"]
            if (not usage["unavailable"] and usage["streamWaitingReads"] == usage["streamQuarantinedConnections"] == "0"
                    and counters["stream_maintenance_owners"] == started_maintenance
                    and all(counters["stream_" + key] == "0" for key in
                            ("owners", "connections", "pending_operations", "retained_chunks"))):
                break
            require(time.monotonic() < until, "stream-handoff-physical-retirement")
            time.sleep(0.025)
        response = result["response"]
        require(result["processReaped"] and result["exitCode"] == 0 and result["decoded"] == [True]
                and result["decoded"][0] is True and response["outcomeKnown"]
                and response["data"]["resolvedRevision"] == revision
                and int(response["data"]["consumption"]["outboundRequests"]) == 1,
                "stream-handoff-original-call-completed")
        return {"activation": result["activation"], "credentialAdopted": True, "executionPermission": False, "journalAndGrantReceiptsUnchanged": True,
                "tenantSessions": {"held": sessions, "adopted": after_adoption, "retired": tenant_sessions(observation, 0)},
                "pendingReadsBeforeAndAfter": [1, 1], "physicalOwnersBeforeAndAfter": [1, 1],
                "readAttempt": pending[0][0], "readOutcome": outcomes[0][1], "readReason": outcomes[0][2],
                "handoffElapsedNanos": elapsed, "finalOwners": 0, "finalQuarantinedConnections": 0,
                "lostStatusSamples": lost,
                "providerMaintenanceOwnersBeforeAndAfter": [int(idle_maintenance), int(counters["stream_maintenance_owners"])],
                "providerMaintenanceOwnersDuringRead": int(started_maintenance),
                "peerContacts": 1, "resolvedRevision": revision, "consumption": response["data"]["consumption"]}, result

    def confirm_replacement(self, client):
        # The restarted node has already authenticated its replacement client.
        # Subsequent operator commands use the exact adopted file.
        require(read_json(client.config) == read_json(self.replacement_client), "stream-handoff-restarted-client")
        client.config = self.original_client
        try:
            rejected = client.call("node", "get", NODE_ID, codes=(4,))
            require(rejected["category"] == "platform-failure" and rejected["outcomeKnown"]
                    and rejected["error"]["code"] == "unauthenticated", "stream-handoff-original-bearer-retired")
        finally:
            client.config = self.replacement_client
