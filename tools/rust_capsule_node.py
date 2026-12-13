"""Finite real-node operations for independently built Rust capsule projects.

This is an isolated acceptance owner, not an SDK runtime or a production trust
bootstrap. It reuses the ordinary CLI, enforced admission and owned processes.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
import time

from tools.build_snapshot import canonical, digest
from tools.phase2_operator_process import Client, Process, require, write_json, read_json
from tools.phase2_operator_scenario import NODE_ID
from tools.phase3_management_scenario import configure_provider_node
from tools.phase3_resource_os import Probe
from tools.phase3_resource_profile import ACTIVE_COUNTERS

MEDIA = "application/vnd.latent.wit-values.v1+json"
MAX_CALLS = 384


class RecordingClient(Client):
    """Keep bounded results from this public-input experiment, never credentials."""
    maximum_calls = MAX_CALLS

    def __init__(self, *args, evidence: Path, invocation_timeout_millis=5000,
                 control_timeout_millis=15000):
        require(invocation_timeout_millis in (5000, 120000), "authoring-invocation-watchdog")
        require(type(control_timeout_millis) is int and control_timeout_millis in (15000, 125000),
                "authoring-control-watchdog")
        super().__init__(*args)
        self.invocation_timeout_millis = invocation_timeout_millis
        self.control_timeout_millis = control_timeout_millis
        self.control_process_seconds = 130 if control_timeout_millis == 125000 else 25
        self.control_attempts = 0
        self.evidence = evidence
        self.retained = 0
        evidence.mkdir(mode=0o700)

    def _control_call(self, *args, **kwargs):
        require(self.calls < self.maximum_calls and self.control_attempts < self.maximum_calls, "authoring-control-count")
        self.control_attempts += 1
        attempt = self.control_attempts
        # Only the explicitly selected TypeScript experiment opts into the
        # guide's existing operator wait. The server still clips ordinary RPCs
        # to its unchanged 120-second configured ceiling; all other profiles
        # retain their original 15-second RPC and 25-second process allowance.
        prefix = () if self.control_timeout_millis == 15000 else (
            "--rpc-timeout-ms", str(self.control_timeout_millis))
        timeout = min(kwargs.pop("timeout", self.control_process_seconds), self.control_process_seconds)
        began = time.monotonic_ns()
        try:
            # Client.call also caps the process at the original overall deadline.
            # This is one attempt, never an uncertain mutation retry.
            return super().call(*prefix, *args, timeout=timeout, **kwargs)
        finally:
            timing = {"schemaVersion": "latent.authoring-control-timing.v1", "attempt": attempt,
                      "elapsedNanos": str(time.monotonic_ns() - began),
                      "rpcTimeoutMillis": self.control_timeout_millis,
                      "processTimeoutMillis": int(timeout * 1000)}
            self.retained += len(json.dumps(timing).encode())
            require(self.retained <= 4 * 1024 * 1024, "authoring-control-retention")
            # Keep the CLI's closed result schema untouched, including failures.
            write_json(self.evidence / f"timing-{attempt:03}.json", timing)

    def _record_control_result(self, arguments, value):
        self.retained += len(json.dumps(value).encode())
        require(self.retained <= 4 * 1024 * 1024, "authoring-control-retention")
        write_json(self.evidence / f"{self.calls:03}.json", value)

    def call(self, *args, **kwargs):
        require(self.calls < self.maximum_calls, "authoring-control-count")
        expected = kwargs.pop("codes", (0,))
        value = self._control_call(*args, codes=(0, 2, 3, 4, 5, 6, 130), **kwargs)
        original_call = self.calls
        self._record_control_result(args, value)
        code = {"success": 0, "local-error": 2, "declared-error": 3, "platform-failure": 4,
                "transport-failure": 5, "not-found": 6, "interrupted": 130}[value["category"]]
        if code not in expected:
            # Read-only failure evidence. Never retry an uncertain mutation or
            # turn a subsequently found receipt into a successful test attempt.
            diagnostics = {"failedCall": original_call, "audit": [], "auditComplete": False}
            commands = []
            if args[:2] in (("deployment", "apply"), ("deployment", "delete")) and "--operation-id" in args:
                operation = args[args.index("--operation-id") + 1]
                commands.insert(0, ("operation", ("deployment", "operation", operation)))
            for name, command in commands:
                try:
                    require(self.calls < self.maximum_calls, "authoring-diagnostic-count")
                    diagnostics[name] = self._control_call(*command, codes=(0, 2, 3, 4, 5, 6, 130))
                except Exception as error:
                    diagnostics[name] = {"diagnosticFailure": type(error).__name__}
            token, seen = None, set()
            for _page in range(8):
                try:
                    require(self.calls < self.maximum_calls, "authoring-diagnostic-count")
                    command = ("audit", "query", "--scope", "tenant", "--page-size", "64")
                    if token is not None:
                        command += ("--page-token", token)
                    page = self._control_call(*command, codes=(0, 2, 3, 4, 5, 6, 130))
                    require(len(json.dumps(diagnostics).encode()) + len(json.dumps(page).encode()) <= 262144,
                            "authoring-diagnostic-retention")
                    diagnostics["audit"].append(page)
                    if page["category"] != "success":
                        break
                    token = page["data"]["page"]["nextPageToken"]
                    if token is None:
                        diagnostics["auditComplete"] = True
                        break
                    require(isinstance(token, str) and token not in seen, "authoring-diagnostic-page-cycle")
                    seen.add(token)
                except Exception as error:
                    diagnostics["auditFailure"] = type(error).__name__
                    break
            write_json(self.evidence / "unexpected-control-diagnostics.json", diagnostics)
        require(code in expected, f"authoring-control-{original_call}-{code}")
        return value


class AuditPageRecordingClient(RecordingClient):
    """Keep a digest and cursor coverage as the receipt for each complete tenant audit response."""

    audit_page_schema = "latent.authoring-control.audit-page.v1"


    def _record_control_result(self, arguments, value):
        if arguments[:4] == ("audit", "query", "--scope", "tenant") and value["category"] == "success":
            # The reader receives and checks the full page. Its receipt binds
            # those bytes without retaining unrelated tenant history twice.
            page = value["data"]
            value = {
                "schemaVersion": self.audit_page_schema, "responseDigest": digest(canonical(value)),
                "coverage": page["coverage"], "returnedRecords": len(page["records"]),
                "hasNextPage": page["page"]["nextPageToken"] is not None,
            }
        super()._record_control_result(arguments, value)


class TenantJournalReader(AuditPageRecordingClient):
    """Page the authenticated tenant journal under its installed retention and the programme deadline."""

    def __init__(self, client, evidence, record_limit):
        require(type(record_limit) is int and 1 <= record_limit <= 16384, "stream-journal-retained-bound")
        super().__init__(client.executable, client.directory, client.cancellation, client.deadline,
                         evidence=evidence, control_timeout_millis=client.control_timeout_millis)
        self.node = client.node
        self.config = client.config
        self.record_limit = record_limit
        # A continuation must scan at least one original record. Share this
        # allowance across all snapshots taken during this installation.
        self.maximum_calls = record_limit + 1

    def _control_call(self, *args, **kwargs):
        options = args[4::2]
        require(args[:4] == ("audit", "query", "--scope", "tenant") and len(args) % 2 == 0
                and options in (("--page-size",), ("--page-size", "--page-token"),
                                ("--page-size", "--from-unix-millis"),
                                ("--page-size", "--from-unix-millis", "--page-token"),
                                ("--page-size", "--from-unix-millis", "--to-unix-millis"),
                                ("--page-size", "--from-unix-millis", "--to-unix-millis", "--page-token")),
                "stream-journal-read-only-query")
        return super()._control_call(*args, **kwargs)


def configure(directory, fixture, port, *, runtime_grants=False, language="rust", noncrypto_entropy=False):
    require(type(noncrypto_entropy) is bool and (not noncrypto_entropy or language == "dotnet"),
            "authoring-noncrypto-entropy-language")
    initial = configure_provider_node(directory, fixture, port)
    settings = read_json(initial)
    settings["credentials"][0]["tenant"] = "examples"
    settings["providers"].pop("blob")
    settings["providers"]["http"]["identity"]["tenant"] = "examples"
    settings["providers"]["bindings"] = [{"name": "http-binding", "tenant": "examples",
        "consumerService": "examples/my-http-status", "providerService": "http-host",
        "contract": "latent:http/client@0.2.0", "providerBinding": "http-installed", "route": "my-http-status"}]
    settings["cache"].update(entries=2, preparations=1)
    if language == "c":
        # This node setting also clips management RPCs. Let durable deployment
        # cleanup use the client's 15 seconds, even when a disk sync stalls.
        # C invocation deadlines and signed project limits remain at 5 seconds.
        settings["execution"]["maximumWallTimeMillis"] = 15000
    if language in {"go", "typescript", "dotnet"}:
        settings["cells"][0]["maximumMemoryBytes"] = 67108864 if language == "go" else 134217728
        settings["execution"]["maximumWallTimeMillis"] = 120000
    settings["catalogs"].update(releaseEntries=8, deployments=24)
    settings["audit"].update(records=1024, diskBytes=16777216)
    if language == "java":
        settings.setdefault("engine", {})["javaGuest"] = True
        settings["execution"]["maximumWallTimeMillis"] = 120000
        for cell in settings["cells"]:
            cell["maximumMemoryBytes"] = 67_108_864
    settings["capabilityPolicies"]["store"] = {
        "maximumRecords": 64, "maximumOutcomes": 128, "maximumCatalogBytes": 4194304,
        "maximumReadOwners": 64, "maximumPageRecords": 16}
    if runtime_grants:
        from tools.guest_runtime_grants import configure as configure_runtime
        templates = ("greeting",) if language == "c" else ("greeting", "word-count", "shipping", "http-status", "recovery")
        configure_runtime(settings, templates, language=language)
    if noncrypto_entropy:
        from tools.dotnet_guest.entropy_grants import configure as configure_entropy
        configure_entropy(settings)
    path = directory / "authoring-node.json"
    write_json(path, settings)
    return path, settings


def deploy(client, source, publication, *, name=None, grants=None, generation="0"):
    value = read_json(source)
    name = name or value["metadata"]["name"]
    value["metadata"]["name"] = name
    value["spec"]["publication"] = publication
    if grants is not None:
        value["spec"]["grants"] = grants
    path = client.directory / f"deployment-{name}-{generation}.json"
    write_json(path, value)
    state = client.call("deployment", "get", name, "--operation-snapshot", codes=(6,) if generation == "0" else (0,))["data"]
    result = client.call("deployment", "apply", path, "--operation-id", f"apply-{name}-{generation}",
                        "--expected-generation", generation, "--expected-state-version", state["stateVersion"])
    require(result["outcomeKnown"], "authoring-deployment-uncertain")
    return {"name": name, "service": value["spec"]["service"], "budget": value["spec"]["resources"],
            "grants": value["spec"]["grants"],
            "generation": result["data"]["receipt"]["objectGeneration"], "publication": publication}


def selected_revision(client, target):
    """Read the global published snapshot, separate from object CAS generation."""
    snapshot = client.call('route', 'get')['data']['snapshot']
    rows = [row for row in snapshot['services'] if row['routeId'] == target['name']]
    require(len(rows) == 1 and len(rows[0]['revisions']) == 1, 'authoring-exact-published-route-required')
    revision = rows[0]['revisions'][0]
    generation = snapshot['generation']
    require(isinstance(generation, str) and generation.isascii() and generation.isdecimal()
            and 0 < int(generation) < 2**64
            and all(isinstance(revision.get(key), str) and revision[key]
                    for key in ('releaseDigest', 'revisionId')), 'authoring-published-revision-invalid')
    return {'publicationId': target['publication'], 'routeGeneration': generation,
            'releaseDigest': revision['releaseDigest'], 'revisionId': revision['revisionId']}


def grant_http(client, node, fixture, publication, target, port):
    descriptors = [row for row in node.startup_record["providers"] if row["capability"] == "latent:http/client@0.2.0"]
    require(len(descriptors) == 1, "authoring-provider-count")
    descriptor = descriptors[0]
    require(descriptor["capability"] == "latent:http/client@0.2.0" and descriptor["tenant"] == "examples"
            and descriptor["profile"] == "bounded-http-v1", "authoring-provider-identity")
    binding = client.directory / "http-binding.json"
    write_json(binding, {"formatVersion": 1, "tenant": "examples", "capability": descriptor["capability"],
        "providerProfile": descriptor["profile"], "configurationDigest": descriptor["configurationDigest"],
        "configurationEpoch": 1, "restriction": {"operations": []}})
    client.call("policy", "--kind", "provider-binding", "apply", "--id", "http-installed", "--file", binding,
                "--operation-id", "install-http", "--expected-generation", "0")
    policy = client.directory / "http-policy.json"
    write_json(policy, {"formatVersion": 1, "tenant": "examples", "rules": [{
        "id": "allow", "effect": "allow", "principals": [{"kind": "administrator", "subject": "workflow-operator"}],
        "services": [target["service"]], "publications": [publication], "capability": descriptor["capability"],
        "operations": ["send"], "resources": {"kind": "http", "origins": [{"scheme": "http", "host": "localhost", "port": port}],
            "methods": ["GET"], "paths": ["/allowed"], "pathPrefixes": []},
        # The provider reserves body + two header copies + header descriptors
        # + canonical-lowering overhead before dispatch (14336 bytes here).
        # The encoded wire limit (8192) alone is not this ownership ceiling.
        "ceiling": {"operations": 1, "inputBytes": 4096, "outputBytes": 16384, "wallTimeMillis": 5000}}]})
    client.call("policy", "apply", "--id", "http-allow", "--file", policy,
                "--operation-id", "grant-http", "--expected-generation", "0")
    return deploy(client, fixture / "my-http-status/deployment.json", publication, generation=str(target["generation"]),
                  grants=target["grants"] + [{"capability": descriptor["capability"], "policy": "http-allow"}])


def start_call(client, target, template, function, arguments, activation, *, wall=None, memory=None):
    path = client.directory / f"{activation}-input.json"
    budget_path = client.directory / f"{activation}-budget.json"
    write_json(path, arguments)
    budget = dict(target["budget"])
    if memory is not None:
        require(type(memory) is int and 0 < memory <= budget["memoryBytes"], "authoring-memory-budget")
        budget["memoryBytes"] = memory
    if wall is not None:
        budget["wallTimeLimitMillis"] = wall
    write_json(budget_path, budget)
    argv = [client.executable, "--output", "json", "--config", str(client.config), "--profile", "operator",
        "--rpc-timeout-ms", str(client.invocation_timeout_millis), "invoke", "--service", target["service"], "--route", target["name"],
        "--contract", f"examples:{template}/api@1.0.0", "--function", function, "--activation-id", activation,
        "--input", str(path), "--budget", str(budget_path), "--budget-profile", "phase3"]
    started_unix_millis = time.time_ns() // 1_000_000
    process = Process(argv, client.directory, client.environment, client.cancellation, maximum=32768,
                      service=getattr(client, 'node', None))
    process.authoring_activation = activation
    process.authoring_started_unix_millis = started_unix_millis
    process.authoring_started = time.monotonic_ns()
    return process


def finish_call(client, process):
    try:
        completed = process.complete(min(client.deadline, time.monotonic() + client.invocation_timeout_millis / 1000 + 3))
    finally:
        process.close()
    value = json.loads(completed.stdout)
    require(value["schemaVersion"] == "latent.cli.result.v1" and completed.returncode in (0, 3, 4, 5), "authoring-invoke-result")
    payload = value["data"].get("payload") or (value["data"].get("declaredError") or {}).get("payload")
    decoded = None
    if payload:
        require(payload["encoding"] == "base64" and payload["mediaType"] == MEDIA and len(payload["data"]) <= 8192,
                "authoring-typed-result")
        decoded = json.loads(base64.b64decode(payload["data"], validate=True))
    result = {"activation": process.authoring_activation, "exitCode": completed.returncode,
        "startedAtUnixMillis": str(process.authoring_started_unix_millis),
        "elapsedNanos": str(time.monotonic_ns() - process.authoring_started), "decoded": decoded,
        "response": value, "processReaped": process.owner.finished}
    write_json(client.evidence / (process.authoring_activation + ".json"), result)
    return result


def call(client, target, template, function, arguments, activation, **kwargs):
    return finish_call(client, start_call(client, target, template, function, arguments, activation, **kwargs))


def assert_value(client, result, expected, code=0):
    matched = (result["exitCode"] == code and result["decoded"] == expected
               and result["response"]["outcomeKnown"] is True)
    if not matched:
        from tools.capsule_invocation_diagnostics import capture
        capture(client, result)
    require(matched, "authoring-application-result")


def dormant_observation(probe, deadline):
    """A pool thread can exit between listing /proc tasks and reading its children."""
    observed = probe.sample()
    interrupted = []
    while (observed['treeComplete'] is False and not observed['disappearedProcesses']
           and observed['observedProcesses'] == 1 and len(observed['processTree']) == 1):
        root = observed['processTree'][0]
        # Never replace an observed extra process, listener or UDP socket.
        if (root['tasks'] is not None or root['listeners'] != 1 or root['udpSockets'] != 0
                or 'tasksAndDescendants' not in root['unavailable']
                or len(interrupted) >= 2 or time.monotonic() >= deadline):
            break
        interrupted.append(observed)
        observed = probe.sample()
        require(observed['identity'] == interrupted[0]['identity'], 'authoring-dormant-process-changed')
    return {'os': observed, **({'incompleteOsScans': interrupted} if interrupted else {})}


def sample(client, probe: Probe, phase, population, *, active=False, first_inventory=None):
    deadline = min(client.deadline, time.monotonic() + 3)
    for attempt in range(64):
        if attempt == 0 and first_inventory is not None:
            inventory = first_inventory
        else:
            inventory = client.call("node", "get", NODE_ID)["data"]["inventory"]
        require(inventory["topology"]["available"] and inventory["topology"]["complete"], "authoring-topology-unavailable")
        topology = inventory["topology"]["entries"]
        cells = inventory["cellCapacity"]
        require(cells and all(cell["observationAvailable"] for cell in cells), "authoring-cells-unavailable")
        occupied = sum(int(cell["active"]) + int(cell["quarantined"]) for cell in cells)
        require(all(int(row["activeCount"]) == 0 and int(row["configuredCount"]) == 0
                    for row in topology if row["ownership"] == "service-resident"), "authoring-resident-app-owner")
        idle = (occupied == 0 and int(inventory["queueDepth"]) == 0
            and all(int(v) == 0 for v in inventory["quotas"]["usage"].values())
            and all(int(row["activeCount"]) == 0 for row in topology if row["ownership"] == "activation-scoped"))
        if active:
            require(occupied == 1 and any(int(value) > 0 for value in inventory["quotas"]["usage"].values()),
                    "authoring-active-owner-missing")
        if active or idle:
            cache = inventory["cacheSummary"]
            require(cache["available"] and int(cache["entries"]) <= 2 and int(cache["preparing"]) <= 1,
                    "authoring-cache-bound")
            physical = dormant_observation(probe, deadline) if phase == 'dormant' and not active else {'os': probe.sample()}
            return {"phase": phase, "dormantDeployments": population, "settlingObservations": attempt + 1,
                    "inventory": inventory, **physical}
        require(time.monotonic() < deadline, "authoring-reclamation-deadline")
        time.sleep(0.01)
    raise ValueError("authoring-reclamation-observation-bound")


def provider_idle(client):
    value = client.call("capability", "list", "--deployment", "my-http-status", "--include-node-usage")["data"]
    require(value["nextPageToken"] is None, "authoring-provider-page-bound")
    counters = value["nodeUsage"]["counters"]
    require(not value["nodeUsage"]["unavailable"] and all(name in counters for name in ACTIVE_COUNTERS),
            "authoring-provider-counters-unavailable")
    require(all(int(counters[name]) == 0 for name in ACTIVE_COUNTERS), "authoring-provider-not-reclaimed")
    return value["nodeUsage"]


def delete_all(client, names):
    for name in names:
        state = client.call("deployment", "get", name, "--operation-snapshot")["data"]
        result = client.call("deployment", "delete", name, "--operation-id", "delete-" + name,
                            "--expected-generation", state["deployment"]["generation"],
                            "--expected-state-version", state["stateVersion"])
        require(result["outcomeKnown"], "authoring-delete-uncertain")
    require(client.call("deployment", "list")["data"]["deployments"] == [], "authoring-deployment-cleanup")
