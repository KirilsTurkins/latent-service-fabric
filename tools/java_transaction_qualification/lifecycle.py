"""Use the same protected node, retained publications and authenticated APIs."""
from __future__ import annotations

import base64
import hashlib
from contextlib import contextmanager
import os
from pathlib import Path
import re
import signal
import sys
import time

from tools.phase2_operator_process import Process, read_json, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, TOKEN, receipt, stop
from tools.rust_capsule_project import read_file

from . import configuration as cfg, read_observer
from .evidence import native
from .inputs import decode, digest, require

KEY = b"aggregate/count"
PATHS = {"command": "/transaction/command", "query": "/transaction/query",
         "scan": "/transaction/scan", "result": "/transaction/result"}
CURRENT_NODE_PROGRAM = (
    'publish', 'authority', 'namespace-create', 'legacy-runtime',
    'diagnostic-metadata', 'diagnostic-runtime', 'legacy-metadata', 'legacy-after-diagnostic',
    'compatible-metadata', 'compatible-runtime', 'compatible-after-crash',
    'writer-metadata', 'writer-runtime', 'restored-runtime',
)
CURRENT_METADATA_SESSIONS = {'publish', 'authority', 'diagnostic-metadata', 'legacy-metadata',
                             'compatible-metadata', 'writer-metadata'}
CURRENT_HTTP_TERMINAL_NODE_PROGRAM = (
    *CURRENT_NODE_PROGRAM[:11],
    'cancellation-legacy-metadata', 'cancellation-legacy-runtime',
    'cancellation-compatible-metadata', 'cancellation-compatible-runtime',
    *CURRENT_NODE_PROGRAM[11:],
)
CURRENT_HTTP_TERMINAL_METADATA_SESSIONS = CURRENT_METADATA_SESSIONS | {
    'cancellation-legacy-metadata', 'cancellation-compatible-metadata'}
PENDING_NODE_PROGRAM = ('publish', 'authority', 'namespace-create', 'legacy-runtime',
                        'pending-original-runtime', 'pending-restored-runtime')
MIGRATION_NODE_PROGRAM = ('publish', 'authority', 'namespace-create', 'legacy-runtime',
                          'compatible-metadata', 'compatible-runtime', 'writer-metadata', 'writer-runtime')
PRECOMMIT_NODE_PROGRAM = ('publish', 'authority', 'namespace-create', 'legacy-runtime',
                          'diagnostic-metadata', 'diagnostic-runtime', 'diagnostic-after-crash')
EARLY_HTTP_NODE_PROGRAM = ('publish', 'authority', 'namespace-create', 'early-http-runtime')
EARLY_HTTP_RECOVERY_NODE_PROGRAM = (*EARLY_HTTP_NODE_PROGRAM, 'early-http-recovery', 'external-dispatch')


class Node:
    def __init__(self, client, executable: Path, directory: Path, *, current_publication_program=False,
                 current_program='terminal'):
        require(type(current_publication_program) is bool
                and (not current_publication_program or getattr(client, 'phase4', False)),
                'explicit-current-node-program')
        require(type(current_program) is str and current_program in {'terminal', 'pending-close', 'pending-migration',
                                                                       'early-http', 'early-http-recovery', 'precommit-crash'}
                and (current_program == 'terminal' or current_publication_program),
                'closed-current-node-program-selection')
        self.client, self.executable, self.directory = client, executable, directory
        self.process, self.ordinal = None, 0
        self.shutdown = []
        self.restore_authority_sessions = 0
        self.current_publication_program = current_publication_program
        self.current_program = current_program
        self.program = {'terminal': CURRENT_NODE_PROGRAM, 'pending-close': PENDING_NODE_PROGRAM,
                        'pending-migration': MIGRATION_NODE_PROGRAM,
                        'early-http': EARLY_HTTP_NODE_PROGRAM, 'early-http-recovery': EARLY_HTTP_RECOVERY_NODE_PROGRAM,
                        'precommit-crash': PRECOMMIT_NODE_PROGRAM}[current_program]
        self.metadata_sessions = CURRENT_METADATA_SESSIONS
        self.current_activation = None

    def select_current_http_terminal_program(self):
        require(self.current_publication_program and self.current_program == 'terminal'
                and self.ordinal == 0 and self.process is None and self.restore_authority_sessions == 0
                and self.program is CURRENT_NODE_PROGRAM and self.metadata_sessions is CURRENT_METADATA_SESSIONS,
                'prestart-current-http-terminal-program')
        self.program = CURRENT_HTTP_TERMINAL_NODE_PROGRAM
        self.metadata_sessions = CURRENT_HTTP_TERMINAL_METADATA_SESSIONS

    def start(self, configuration: Path, *, restore_authority=False, current_session=None):
        require(type(restore_authority) is bool, "explicit-restore-authority-session")
        if restore_authority:
            require(self.current_program not in {'early-http', 'early-http-recovery'}, 'early-http-cannot-install-restore-authority')
            require(self.current_program not in {'precommit-crash', 'pending-migration'}, 'program-cannot-install-restore-authority')
            settings = read_json(configuration)
            state = settings.get("state")
            require(not self.current_publication_program
                    or self.ordinal - self.restore_authority_sessions == len(self.program) - 1,
                    'current-restore-authority-after-writer-retirement')
            require(current_session is None and self.process is None and self.restore_authority_sessions == 0
                    and isinstance(state, dict) and type(state.get("formatVersion")) is int
                    and state.get("formatVersion") == 2
                    and state.get("operations") == [] and state.get("createIfMissing") is False,
                    "bounded-current-restore-authority-session")
            self.restore_authority_sessions += 1
        elif self.current_publication_program:
            position = self.ordinal - self.restore_authority_sessions
            require(self.process is None and position < len(self.program)
                    and current_session == self.program[position], 'bounded-current-node-session-program')
            settings = read_json(configuration)
            state = settings.get('state')
            require(isinstance(state, dict) and type(state.get('formatVersion')) is int
                    and state['formatVersion'] == 2 and isinstance(state.get('operations'), list),
                    'current-node-session-state-owner')
            operations = state['operations']
            if current_session in self.metadata_sessions:
                require(operations == [], 'metadata-session-cannot-install-runtime')
            else:
                require(len(operations) == 3 and len({row['publication'] for row in operations}) == 1
                        and {row['function'] for row in operations} == {'update', 'query', 'scan'},
                        'one-current-runtime-per-session')
        else:
            require(current_session is None and self.process is None and self.ordinal - self.restore_authority_sessions < 6,
                    "bounded-exclusive-node-session")
        self.ordinal += 1
        startup_began = time.monotonic()
        process = Process([str(self.executable), "serve", "--config", str(configuration)], self.directory,
            dict(self.client.environment, HOME=str(self.directory)), self.client.cancellation, maximum=262144)
        try:
            started = process.line(min(self.client.deadline, time.monotonic() + 120))
            process.startup_record = started
            endpoint = started.get("endpoint", "")
            require(re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", endpoint), "actual-node-endpoint")
            path = self.client.directory / f"client-{self.ordinal}.json"
            write_json(path, {"formatVersion": 1, "defaultProfile": "operator", "profiles": [{
                "name": "operator", "endpoint": "http://" + endpoint, "tenant": cfg.TENANT, "token": TOKEN,
                "connectTimeoutMillis": 2000, "rpcTimeoutMillis": 15000}]})
            self.client.config, self.client.node = path, process
            until = min(self.client.deadline, time.monotonic() + 10)
            while True:
                actual = self.client.call("node", "get", NODE_ID)["data"]
                if actual["inventory"]["health"]["ready"]:
                    break
                require(time.monotonic() < until, "actual-node-readiness")
                time.sleep(0.025)
            self.process = process
            self.client.evidence.record(f"node-{self.ordinal}-started", started)
            return process
        except BaseException:
            startup_elapsed_millis = max(0, int((time.monotonic() - startup_began) * 1000))
            self.client.node = None
            self.process = None
            process.close()
            self.client.evidence.write(f"node-{self.ordinal}-startup.stdout", bytes(process.buffers[0]))
            self.client.evidence.write(f"node-{self.ordinal}-startup.stderr", bytes(process.buffers[1]))
            self.client.evidence.record(f"node-{self.ordinal}-startup-failure", {
                "exitStatus": process.owner.process.returncode, "reaped": process.closed and process.owner.finished,
                "started": getattr(process, "startup_record", None),
                "startupElapsedMillis": startup_elapsed_millis})
            raise

    def stop(self):
        require(self.process is not None, "original-node-owner-required")
        process = self.process
        try:
            with self.client.cancellation.defer():
                try:
                    stop(self.client, process)
                finally:
                    self.client.evidence.write(f"node-{self.ordinal}.stdout", bytes(process.buffers[0]))
                    self.client.evidence.write(f"node-{self.ordinal}.stderr", bytes(process.buffers[1]))
                observed = stopped_record(process)
                self.client.evidence.record(f"node-{self.ordinal}-stopped", observed)
                require_retirement(observed["record"]["report"])
                self.shutdown.append(observed)
        finally:
            self.process = None

    def close(self):
        if self.process is not None:
            process = self.process
            try:
                self.stop()
            finally:
                process.close()

    def crash(self):
        """A controlled kill of this still-reserved leader, never a peer PID."""
        require(self.process is not None, "original-node-owner-required")
        process = self.process
        self.client.node = None
        try:
            require(not process.owner.exited(), "crash-requires-live-original-leader")
            os.kill(process.owner.process.pid, signal.SIGKILL)
            actual = process.complete(min(self.client.deadline, time.monotonic() + 10))
            require(actual.returncode == -signal.SIGKILL, "actual-controlled-node-crash")
        finally:
            process.close()
            self.process = None
            self.client.evidence.write(f"node-{self.ordinal}-crash.stdout", bytes(process.buffers[0]))
            self.client.evidence.write(f"node-{self.ordinal}-crash.stderr", bytes(process.buffers[1]))
            self.client.evidence.record(f"node-{self.ordinal}-crash", {
                "exitStatus": process.owner.process.returncode, "processId": process.owner.process.pid,
                "reaped": process.closed and process.owner.finished,
                "cleanShutdownObserved": False, "nativeRetirementReportObserved": False})


class Peer:
    def __init__(self, client, directory: Path, tls: Path, credential: Path, incarnation: str, *, session=1, port=0,
                 current_declaration: Path | None = None):
        require(type(session) is int and 1 <= session <= 3 and type(port) is int and 0 <= port <= 65535,
                "original-counted-recipient-session")
        self.client, self.directory, self.incarnation = client, directory, incarnation
        self.current_http = current_declaration is not None
        self.session = session
        self.prefix = "recipient" if session == 1 else f"recipient-{session}"
        environment = dict(client.environment, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
        arguments = [sys.executable, "-m", "tools.java_transaction_qualification.provider",
            "--root", str(directory), "--tls", str(tls), "--token-file", str(credential),
            "--incarnation", incarnation, "--deadline", str(client.deadline),
            "--session", str(session), "--port", str(port)]
        if self.current_http:
            from .current_recipient import endpoint
            require(current_declaration.is_absolute() and current_declaration.is_file()
                    and not current_declaration.is_symlink(), "owned-current-recipient-declaration")
            declaration = decode(read_file(current_declaration, 8192), 8192)
            require(declaration == endpoint(declaration["origin"], incarnation)
                    and declaration["origin"]["port"] == port, "exact-current-recipient-listener")
            arguments = [sys.executable, "-m", "tools.java_transaction_qualification.current_recipient",
                         "--root", str(directory), "--tls", str(tls), "--credential-file", str(credential),
                         "--declaration", str(current_declaration), "--deadline", str(client.deadline),
                         "--session", str(session)]
        self.process = Process(arguments, client.directory,
            environment, client.cancellation, maximum=262144)
        self.shutdown = None
        try:
            started = self.process.line(min(client.deadline, time.monotonic() + 10))
            fields = {"port", "providerIncarnation"} if not self.current_http else {
                "schemaVersion", "port", "endpointIncarnation"}
            require(set(started) == fields
                    and type(started["port"]) is int and 1 <= started["port"] <= 65535
                    and started["endpointIncarnation" if self.current_http else "providerIncarnation"] == incarnation
                    and (not self.current_http or started["schemaVersion"] ==
                         "latent.synthetic.current-post-recipient-started.v1")
                    and (port == 0 or started["port"] == port),
                    "actual-owned-recipient-listener")
            self.port = started["port"]
            client.evidence.record(self.prefix + "-started", started)
        except BaseException:
            self.process.close()
            raise

    def stop(self):
        require(self.shutdown is None, "original-recipient-stop-once")
        with self.client.cancellation.defer():
            self.process.stop()
            lines = bytes(self.process.buffers[0]).splitlines()
            require(len(lines) == 1, "original-recipient-stopped-record")
            observed = decode(lines[0], 8192)
            if self.current_http:
                from .current_recipient import stopped_observation
            else:
                from .provider import stopped_observation
            stopped_observation(observed, self.incarnation)
            require(self.process.closed and self.process.owner.finished
                    and self.process.owner.process.returncode == 0, "actual-recipient-retirement")
            self.shutdown = {"reaped": True, "processId": self.process.owner.process.pid, "record": observed}
            self.client.evidence.write(self.prefix + ".stdout", bytes(self.process.buffers[0]))
            self.client.evidence.write(self.prefix + ".stderr", bytes(self.process.buffers[1]))
            self.client.evidence.record(self.prefix + "-stopped", self.shutdown)

    def close(self):
        if self.shutdown is None:
            try:
                self.stop()
            finally:
                self.process.close()


def admission_lease_interval(client):
    # This is the original configured five-second supply-chain lease, not a
    # readiness witness. Call only after physical retirement of the original
    # process, including a reaped controlled crash; this wait supplies no clean
    # shutdown report.
    until = time.monotonic() + 6
    require(until < client.deadline, "original-admission-lease-interval")
    while time.monotonic() < until:
        client.cancellation.check()
        time.sleep(min(0.1, until - time.monotonic()))


def publish(client, signed: Path, items) -> dict[str, str]:
    release_set = read_json(signed / "release-set.json")
    require(release_set["trust"] == "ephemeral-native-package-test-only"
            and int(release_set["expiresAtUnixSeconds"]) > time.time() + 300, "fresh-native-package-fixture-trust")
    result = {}
    for item in items:
        if item.name == "forbidden-http":
            continue
        selected = [row for row in release_set["releases"] if row["name"] == "java718-" + item.name]
        require(len(selected) == 1 and selected[0]["componentDigest"] == item.component_digest,
                "original-signed-component-association")
        original = selected[0]
        root = signed / original["name"]
        operation = "java-publish-" + item.name
        data = client.call("release", "publish-package", root / "package", "--evidence", root / "evidence/index.json",
                           "--operation-id", operation, "--expected-generation", "0")["data"]
        actual = data["operation"]
        require(data["release"]["digest"] == item.component_digest
                and actual["publication"]["id"].startswith("publication:sha256:"), "actual-signed-publication")
        require(client.call("release", "operation", operation)["data"]["receipt"] == actual,
                "original-publication-operation-lookup")
        result[item.name] = actual["publication"]["id"]
        client.evidence.passed("publish-" + item.name, {"signed": original, "admission": actual})
    from .diagnostic_inputs import NAME
    expected = 5 if any(item.name == NAME for item in items) else 4
    require(len(result) == expected and len(set(result.values())) == expected, "exact-distinct-original-publications")
    return result


def inspect(client, node: Path, configuration: Path, operations, *, stage="transaction-host-inspection",
            intent_operation="put-once"):
    from .policies import ObservedHosts
    value = decode(native(client, node, stage, "inspect-transaction-hosts",
                          "--config", configuration, timeout=120), 262144)
    observed = ObservedHosts.read(value, operations, diagnostic=len(operations) == 15,
                                  intent_operation=intent_operation)
    # Business inspection still opens/retire the real control catalog owner.
    # Its persisted clock floor cannot be reused immediately by another boot.
    admission_lease_interval(client)
    return observed


def inspect_event_profile(client, node: Path, configuration: Path):
    """Capture the original configured-provider preview, without granting authority."""
    value = decode(native(client, node, "event-provider-preview", "inspect-configured-event-effects",
                          "--config", configuration, timeout=120), 262144)
    require(isinstance(value, dict) and set(value) == {"schemaVersion", "adapters"}
            and value["schemaVersion"] == "latent.configured-event-effect-inspection.v1"
            and isinstance(value["adapters"], list) and 0 < len(value["adapters"]) <= 16,
            "actual-configured-event-profile-preview")
    admission_lease_interval(client)
    return value


def inspect_event_host(client, node: Path, configuration: Path, operations: list[dict],
                       requirements: bytes, preview: dict):
    """Cross-check original native host and provider observations; install nothing."""
    from .event_hosts import ObservedEventHost
    value = decode(native(client, node, "event-host-inspection", "inspect-transaction-hosts",
                          "--config", configuration, timeout=120), 262144)
    observed = ObservedEventHost.read(value, preview, operations, requirements)
    admission_lease_interval(client)
    return observed


def namespace_arguments(publication: str):
    require(re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication), "original-authorization-publication")
    return ("--namespace", cfg.NAMESPACE, "--incarnation", "1", "--authorization-publication", publication)


def schema(item) -> str:
    raw = read_file(item.directory / "project/transaction-binding.json", 128 * 1024)
    require(digest(raw) == item.companion_digest, "retained-original-companion")
    value = decode(raw)
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", value["stateSchema"]), "original-signed-state-schema")
    return value["stateSchema"]


def operator_actor(subject=cfg.OPERATOR):
    """Describe the same OriginalCaller identity; this grants no authority."""
    framed = bytearray(b"latent.host-recovery-scope.v1\0\x01")
    for value in (cfg.TENANT, "administrator", subject):
        raw = value.encode("utf-8")
        require(0 < len(raw) <= 256, "bounded-original-operator-identity")
        framed.extend(len(raw).to_bytes(2, "little"))
        framed.extend(raw)
    return "administrator:recovery:sha256:" + hashlib.sha256(framed).hexdigest()


def create_namespace(client, item, publication):
    quotas = {name: "8388608" for name in ("stateBytes", "resultBytes", "effectBytes", "payloadBytes")}
    quotas.update(stateKeys="4096", resultRows="4096", effectRows="4096", recoveryBytes="1048576")
    path = client.directory / "namespace-create.json"
    write_json(path, {"stateSchema": schema(item), "quota": quotas})
    result = client.call("state", "create", *namespace_arguments(publication), "--operation-id", "java-create",
                         "--expected-generation", "0", "--configuration", path)
    actual = result["data"]["receipt"]
    require(result["outcomeKnown"] and actual["operationId"] == "java-create"
            and actual["authenticatedOperator"] == operator_actor()
            and actual["stateSchema"] == schema(item)
            and result["data"]["auditAcknowledgement"] is not None, "actual-authorized-namespace-create")
    client.evidence.passed("namespace-create", result["data"])
    return actual


def inspect_namespace(client, publication):
    arguments = ("state", "inspect", *namespace_arguments(publication))
    cutoff = min(client.deadline, time.monotonic() + 25)
    for attempt in range(8):
        require(time.monotonic() < cutoff, "original-namespace-inspection-cutoff")
        result = client.call(*arguments, codes=(0, 5),
                            timeout=min(25, cutoff - time.monotonic()), cutoff=cutoff)
        state = read_observer.namespace_kind(result)
        require(time.monotonic() < cutoff, "original-namespace-inspection-cutoff")
        if state == "success":
            break
        if attempt < 7:
            read_observer.pause(cutoff, "original-namespace-inspection-cutoff")
    else:
        raise ValueError("original-namespace-inspection-read-bound")
    value = result["data"]["namespace"]
    require(isinstance(value, dict) and re.fullmatch(r"0|[1-9][0-9]*", value["commandCount"]),
            "actual-namespace-command-count")
    return value


def deployment_metadata(client, signed: Path, item, publication: str, grants):
    manifest = read_json(signed / ("java718-" + item.name) / "deployment.json")
    require(manifest["spec"]["release"] == item.component_digest, "original-deployment-component")
    manifest["spec"].update(publication=publication, grants=grants)
    prior = client.call("deployment", "get", cfg.DEPLOYMENT, "--operation-snapshot", codes=(0, 6))["data"]
    path = client.directory / f"deployment-{client.calls}.json"
    write_json(path, manifest)
    operation = f"java-deploy-{client.calls}"
    receipt(client.call("--rpc-timeout-ms", "300000", "deployment", "apply", path, "--operation-id", operation,
        "--expected-generation", prior["deployment"]["generation"] if prior.get("deployment") else "0",
        "--expected-state-version", prior["stateVersion"], timeout=310), operation)
    deployed = client.call("deployment", "get", cfg.DEPLOYMENT)["data"]["deployment"]
    snapshot = client.call("route", "get")["data"]["snapshot"]
    selected = [row for row in snapshot["services"] if row["routeId"] == cfg.DEPLOYMENT]
    require(len(selected) == 1 and len(selected[0]["revisions"]) == 1, "one-actual-route-revision")
    target = {"service": cfg.SERVICE, "contract": cfg.CONTRACT, "route": cfg.DEPLOYMENT,
        "publication": publication, "revision": selected[0]["revisions"][0]["revisionId"],
        "deploymentGeneration": int(deployed["generation"])}
    return deployed, target


def bind_http_routes(client, authority: str, item, target):
    for mode in PATHS:
        function = mode if mode in {"query", "scan"} else "update"
        _trigger(client, authority, item, dict(target, function=function), mode)


def deploy(client, signed: Path, item, publication: str, grants, authority: str):
    deployed, target = deployment_metadata(client, signed, item, publication, grants)
    bind_http_routes(client, authority, item, target)
    case = 'deploy-' + item.name
    if case in getattr(client.evidence, 'cases', []):
        case += '-generation-' + deployed['generation']
    client.evidence.passed(case, {"deployment": deployed, "selectedTarget": target})
    return target


def _trigger(client, authority, item, target, mode):
    name = "java-transaction-" + mode
    prior = client.call("trigger", "get", name, codes=(0, 6))["data"]
    configuration = {"profile": "transaction-http-v1", "scheme": "http", "host": authority,
        "path": PATHS[mode], "pathMatch": "exact", "method": "POST" if mode == "command" else "GET",
        "transactionMode": "query" if mode == "scan" else mode,
        "namespace": cfg.NAMESPACE, "incarnation": "1", "stateSchema": schema(item),
        "companionDigest": item.companion_digest, "stateBinding": cfg.DEPLOYMENT, "resultPolicy": cfg.RESULT_POLICY}
    if mode == "command":
        configuration["preconditionKey"] = base64.b64encode(KEY).decode()
    path = client.directory / f"{name}-{client.calls}.json"
    write_json(path, {"apiVersion": "latent.dev/v1alpha1", "kind": "HttpTrigger",
        "metadata": {"name": name, "tenant": cfg.TENANT}, "spec": {"target": target, "configuration": configuration}})
    operation = f"java-trigger-{client.calls}"
    result = client.call("trigger", "apply", path, "--operation-id", operation,
        "--expected-generation", prior["trigger"]["generation"] if prior["trigger"] else "0",
        "--expected-state-version", prior["stateVersion"])
    receipt(result, operation)


@contextmanager
def as_user(client, subject=cfg.ALICE, *, credential=None):
    require(subject in cfg.TOKENS and client.node is not None, "actual-configured-transport-user")
    path = client.directory / f"user-profile-{client.calls}.json"
    write_json(path, {"formatVersion": 1, "defaultProfile": "operator", "profiles": [{"name": "operator",
        "endpoint": "http://" + client.node.startup_record["endpoint"],
        "tenant": "foreign" if subject == cfg.FOREIGN else cfg.TENANT, "token": cfg.TOKENS[subject] if credential is None else credential,
        "connectTimeoutMillis": 2000, "rpcTimeoutMillis": 15000}]})
    original = client.config
    client.config = path
    try:
        yield
    finally:
        client.config = original


def lookup(client, publication, original_key, *, credential=None):
    with as_user(client, credential=credential):
        return client.call("transaction", "lookup", *namespace_arguments(publication),
                           "--operation", "update", "--client-key", original_key,
                           codes=(0, 3))["data"]["command"]


def effect(client, publication, original_key, effect_id):
    with as_user(client):
        return client.call("transaction", "effect", *namespace_arguments(publication), "--operation", "update",
                           "--client-key", original_key, "--effect-id", effect_id)["data"]["effect"]


def require_retirement(report):
    """Positive actual owner counters; idle work is not physical retirement."""
    require(report["clean"] is True, "actual-node-clean-retirement")
    for name in ("activeConnections", "activeRpcs", "activeControlJobs", "activeActivations",
                 "cancellationRegistrations", "observerCorrelations", "quotaReservations", "queuedReservations",
                 "reservedCpuFuel", "reservedMemoryBytes", "activeLeases", "queuedActivations", "quarantinedCells",
                 "activeBackendInvocations", "instanceReservations", "preparingComponents", "liveStores",
                 "liveHostStates", "liveInstances", "liveTemporaryBuffers", "liveCancellationProbes"):
        require(type(report[name]) is int and report[name] == 0, "actual-node-retired-owner-counter")
    state = report.get("state")
    if isinstance(state, dict) and "storePhysicallyRetired" in state:
        counts = {"liveStorageWorkers", "liveStorageOwners", "queuedStorageRetirements",
                  "acceptedStorageJobs", "storageRetainedBytes", "ordinaryNativeReservations",
                  "recoveryNativeReservations", "ordinaryNativeBytes", "recoveryNativeBytes", "namespaceOwners"}
        require(set(state) == counts | {"clean", "quarantined", "storePhysicallyRetired", "nativePhysicallyRetired"}
                and state["clean"] is True and state["quarantined"] is False
                and state["storePhysicallyRetired"] is True and state["nativePhysicallyRetired"] is True,
                "actual-current-state-physical-retirement")
        require(all(type(state[name]) is int and state[name] == 0 for name in counts),
                "actual-current-state-retired-owner-counters")
        return
    require(isinstance(state, dict) and state["clean"] is True
            and state["nativeQuarantined"] is False and state["storeQuarantined"] is False
            and state["storeEngine"] == "closed" and state["storeThreadsJoined"] > 0,
            "actual-protected-engine-closed")
    for name in ("ordinaryReservations", "ordinaryBytes", "recoveryReservations", "recoveryBytes",
                 "storeAcceptedJobs", "storeRetainedBytes", "storePhysicalOwners", "storeQueuedRetirements",
                 "storeLiveWorkers"):
        require(type(state[name]) is int and state[name] == 0, "actual-state-physical-retirement")
