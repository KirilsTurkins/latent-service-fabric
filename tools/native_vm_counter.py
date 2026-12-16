"""Stateful package exercise for the isolated native VM, using installed tools only."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile

NAME = "native-counter"
SERVICE = "examples/native-counter"
CONTRACT = "examples:native-counter/api@1.0.0"
STATE = "latent:state/key-value@0.2.0"
NAMESPACE = "transactional-aggregate"
DATA = ["acquire-command", "acquire-query", "info", "query-info", "get", "get-query",
        "scan", "scan-query", "describe-page", "page-next", "put", "delete", "commit", "read-result"]
POLICY = "native-counter-state"


def state_profile(root: Path, identifier: str) -> dict:
    return {"formatVersion": 2, "storeIdentity": identifier, "configurationEpoch": 1,
            "createIfMissing": True, "checkpointRoot": str(root / "state-checkpoint"),
            "startupTimeoutMillis": 60000,
            "store": {"cacheBytes": 8388608, "maximumFileBytes": 268435456, "maximumLogicalBytes": 33554432,
                      "maximumReadViews": 8, "maximumRows": 16384, "maximumViewAgeMillis": 30000,
                      "ordinary": {"acceptedJobs": 32, "activeReads": 2, "maximumJobBytes": 41943040,
                                   "queuedJobs": 8, "retainedBytes": 117440512, "workers": 3},
                      "recovery": {"acceptedJobs": 8, "maximumJobBytes": 8396800,
                                   "queuedJobs": 4, "retainedBytes": 16777216, "workers": 1}},
            "native": {"maximumLifetimeMillis": 180000,
                       "ordinary": {"bytes": 268435456, "maximumReservationBytes": 67108864, "slots": 128},
                       "recovery": {"bytes": 268435456, "maximumReservationBytes": 67108864, "slots": 8}},
            "dispatcher": {"acceptedJobs": 16, "maximumCommandOwners": 128, "pageBytes": 1048576,
                           "pageRows": 16, "perTenantJobs": 1, "pollIntervalMillis": 100, "queuedJobs": 4,
                           "retainedBytes": 83886080, "scanPagesPerTick": 4, "workers": 2},
            "tenantQuotas": [{"tenant": "examples", "limits": {
                "metadataRows": 8192, "metadataBytes": 16777216, "stateKeys": 8192, "stateBytes": 16777216,
                "resultRows": 8192, "resultBytes": 16777216, "effectRows": 8192, "effectBytes": 16777216,
                "payloadBytes": 16777216, "recoveryBytes": 8388608,
                "tombstoneKeys": 8192, "tombstoneBytes": 16777216}}], "operations": []}


class Counter:
    def __init__(self, plan, guest, *, release_directory=None):
        self.plan, self.g = plan, guest
        self.prefix = Path(plan.get("localDirectory", guest.PREFIX))
        self.config = self.prefix / "config" if plan.get("localDirectory") else guest.CONFIG
        self.node = self.config / "node.json"
        self.root = Path(plan.get("inputDirectory", guest.ROOT))
        self.client = self.root / "counter-user.json"
        self.current = release_directory or self.prefix / "current"
        release = self.current
        if "counterRelease" in plan:
            release = self.prefix / "releases" / plan["counterRelease"]
        self.example = release / "examples/counter"
        self.fixture = Path(plan["counterFixture"])
        self.operator = self.config / "client/client.json"

    def record(self, name, document):
        path = self.root / ("counter-" + name + ".json")
        self.g.write(path, document)
        return path

    def replace_node(self, document):
        # The controller owns this change. Preserve the installer's protected mode and group.
        original = self.node.lstat()
        self.g.require(stat.S_ISREG(original.st_mode) and original.st_uid == os.geteuid()
                       and not original.st_mode & 0o027, "protected-counter-node-configuration")
        temporary = self.node.with_name("node.next")
        self.g.write(temporary, document)
        os.chown(temporary, original.st_uid, original.st_gid)
        temporary.chmod(stat.S_IMODE(original.st_mode))
        temporary.replace(self.node)

    def configure(self):
        node = self.g.value(self.node)
        self.g.require("state" not in node, "counter-expects-first-enablement")
        if node["supplyChain"]["mode"] == "trusted-local":
            policy = self.config / "admission-policy.json"
            self.g.write(policy, self.g.value(Path(self.plan["admissionPolicy"])))
            node["supplyChain"] = {"mode": "enforced", "policyFile": str(policy)}
        self.g.require(node["supplyChain"]["mode"] == "enforced", "counter-test-admission-required")
        node["execution"].update(maximumCpuFuel=2000000000, maximumWallTimeMillis=120000, maximumLogBytes=16384)
        node["capabilityPolicies"] = {"formatVersion": 1, "maximumControlJobs": 2}
        node["budgetProfile"] = {"mode": "phase4", "maximumEffectCount": 2, "maximumOutboundRequests": 1,
                                 "maximumStateReadBytes": 4194304, "maximumStateWriteBytes": 2097152}
        node["state"] = state_profile(Path(node["dataDirectory"]), node["nodeId"])
        user = {"role": "invoke", "subject": "counter-user", "tenant": "examples", "token": secrets.token_urlsafe(32)}
        node["credentials"].append(user)
        client = self.g.value(self.operator)
        client["profiles"][0]["token"] = user["token"]
        self.g.write(self.client, client)
        self.replace_node(node)

    def enable(self):
        self.configure()
        prepared = self.g.bootstrap(self.plan, "prepare-state-roots")[1]
        self.g.require(prepared["createdStoreRoot"] and prepared["createdCheckpointRoot"], "first-state-roots-created")
        for key in ("storeRoot", "checkpointRoot"):
            path = Path(prepared[key])
            self.g.require(path.is_dir() and not path.is_symlink() and path.stat().st_mode & 0o777 == 0o700
                           and path.stat().st_uid != 0, "private-state-root-required")

    def call(self, *arguments, user=False, codes=(0,), full=False):
        code, output = self.g.run([self.current / "bin/latent", "--phase4", "--config",
                                   self.client if user else self.operator, "--output", "json",
                                   "--rpc-timeout-ms", "120000", *arguments], codes=codes, timeout=130)
        result = json.loads(output)
        self.g.require(result.get("schemaVersion") == "latent.cli.result.v1", "counter-cli-schema")
        if code in (0, 3):
            category = "success" if code == 0 else "declared-error"
            self.g.require(result["outcomeKnown"] and result["category"] == category, "counter-outcome-required")
        return result if full else result["data"]

    def publish(self):
        release = self.call("release", "publish-package", self.fixture / "package", "--evidence",
                            self.fixture / "evidence/index.json", "--operation-id", "publish-counter",
                            "--expected-generation", "0")["release"]
        self.g.require(release["digest"] == "sha256:" + self.g.digest(self.example / "component.wasm"),
                       "published-counter-component-identity")
        return {"componentDigest": release["digest"], "publication": release["publication"]["id"]}

    def active(self, selected):
        active = self.g.value(self.node)
        state = active["state"]
        state["createIfMissing"] = False
        state["operations"] = [dict(selected, tenant="examples", contract=CONTRACT, function=name, deployment=NAME,
            route=NAME, binding=NAME, companionDigest="sha256:" + self.g.digest(self.example / "transaction-binding.json"),
            incarnation=1, resultPolicy=POLICY, statePolicies=[POLICY]) for name in ("update", "query")]
        return active

    def inspect(self, selected):
        active = self.active(selected)
        state = active["state"]
        self.replace_node(active)
        identity = self.g.service_identity() if os.geteuid() == 0 and not self.plan.get("localDirectory") else None
        status, output = self.g.run([self.current / "bin/latentd", "inspect-transaction-hosts",
                                     "--config", self.node], identity=identity, timeout=120)
        hosts = json.loads(output)
        self.g.require(status == 0 and hosts["schemaVersion"] == "latent.transaction-host-inspection.v1"
                       and not hosts["deferredHttp"] and not hosts.get("deferredEvent"), "observed-counter-hosts")
        self.replace_node(dict(active, state=dict(state, operations=[])))
        return hosts

    def deploy(self, selected, hosts):
        rules = []
        for kind, subject, operations in (("user", "counter-user", DATA),
                ("administrator", "installation-operator", ["namespace-create", "namespace-inspect"])):
            caller, = (row for row in hosts["configuredTransportCallers"] if row["subject"] == subject)
            self.g.require(caller["tenant"] == "examples" and caller["ownerKind"] == kind
                           and caller["recoveryKind"] == "original-caller", "observed-original-counter-owner")
            scope = {"namespace": NAMESPACE, "incarnation": 1, "entity": None, "resultPolicy": POLICY,
                     "recoveryKind": caller["recoveryKind"], "recoveryScope": caller["recoveryScope"]}
            rules.append({"id": kind, "effect": "allow", "principals": [{"kind": kind, "subject": subject}],
                          "services": [SERVICE], "publications": [selected["publication"]], "capability": STATE,
                          "operations": operations, "resources": {"kind": "state", "scopes": [scope]},
                          "ceiling": {"operations": 256, "inputBytes": 2097152, "outputBytes": 2097152,
                                      "wallTimeMillis": 30000}})
        binding = {"formatVersion": 1, "tenant": "examples", "capability": STATE,
                   "providerProfile": hosts["stateProviderProfile"],
                   "configurationDigest": hosts["stateConfigurationDigest"],
                   "configurationEpoch": int(hosts["stateConfigurationEpoch"]), "restriction": {"operations": []}}
        policy = {"formatVersion": 1, "tenant": "examples", "rules": rules}
        for kind, name, source in (("provider-binding", NAME, binding), ("policy", POLICY, policy)):
            receipt = self.call("policy", "--kind", kind, "apply", "--id", name, "--file", self.record(kind, source),
                                "--operation-id", name, "--expected-generation", "0")["receipt"]
            self.g.require(receipt["operationId"] == name, "counter-binding-policy-receipt")
        deployment = self.g.value(self.example / "deployment.json")
        deployment["spec"].update(publication=selected["publication"],
                                  grants=[{"capability": STATE, "policy": POLICY, "operations": DATA}])
        prior = self.call("deployment", "get", NAME, "--operation-snapshot", codes=(6,))
        self.call("deployment", "apply", self.record("deployment", deployment), "--operation-id", "deploy-counter",
                  "--expected-generation", "0", "--expected-state-version", prior["stateVersion"])

    def authority(self, selected):
        return ("--namespace", NAMESPACE, "--incarnation", "1",
                "--authorization-publication", selected["publication"])

    def create(self, selected, *, result_rows=64):
        self.g.require(type(result_rows) is int and 2 <= result_rows <= 64, "counter-result-rows")
        quota = {"stateKeys": "64", "stateBytes": "4194304", "resultRows": str(result_rows), "resultBytes": "8388608",
                 "effectRows": "96", "effectBytes": "4194304", "payloadBytes": "4194304", "recoveryBytes": "1048576"}
        schema = self.g.value(self.example / "transaction-binding.json")["stateSchema"]
        document = self.record("namespace", {"stateSchema": schema, "quota": quota})
        result = self.call("state", "create", *self.authority(selected), "--operation-id", "create-counter",
                           "--expected-generation", "0", "--configuration", document)
        self.g.require(result["auditAcknowledgement"] is not None, "audited-counter-namespace")
        resources = self.g.value(self.example / "deployment.json")["spec"]["resources"]
        self.record("write-budget", dict(resources, wallTimeLimitMillis=20000))
        self.record("read-budget", dict(resources, stateWriteBytes=0, wallTimeLimitMillis=20000))
        self.record("commit", [7, False])
        self.record("reject", [90, True])
        self.record("query", [])

    def request(self, name, minimum=None):
        query = name == "query"
        flags = [] if query else ["--client-key", "counter-" + name]
        if minimum:
            flags.extend(["--minimum-view-version", minimum])
        return ("transaction", "query" if query else "invoke", "--namespace", NAMESPACE, "--incarnation", "1",
                         "--service", SERVICE, "--contract", CONTRACT, "--function", "query" if query else "update",
                         "--route", NAME, "--input", self.root / ("counter-" + name + ".json"),
                         "--budget", self.root / ("counter-" + ("read" if query else "write") + "-budget.json"),
                         *flags)

    def execute(self, name, minimum=None):
        return self.call(*self.request(name, minimum), user=True, codes=(3,) if name == "reject" else (0,))

    def prepare(self, selected):
        publication = selected["publication"]
        status = self.call("release", "lifecycle", "--publication", publication)["status"]
        self.g.require(status["record"]["componentDigest"] == selected["componentDigest"]
                       and status["eligibility"] == "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE", "eligible-counter")
        generation = status["record"]["generation"]
        prepared = self.call("release", "prepare", "--publication", publication, "--lifecycle-generation", generation,
                             "--maximum-wait-ms", "120000")
        self.g.require(prepared["componentDigest"] == selected["componentDigest"] and prepared["prepared"]
                       and prepared["executionAuthorized"] is False, "prepared-counter-publication")

    def lookup(self, selected, name):
        return self.call("transaction", "lookup", *self.authority(selected), "--operation", "update",
                         "--client-key", "counter-" + name, user=True, codes=(3,) if name == "reject" else (0,))["command"]

    def check_value(self, result, rejected=False):
        expected = [{"err": "rejected"}] if rejected else [{"ok": "7"}]
        payload = result["value"]["payload"]
        self.g.require(result["kind"] == ("business-rejection" if rejected else "success")
                       and result["value"]["mediaType"] == "application/vnd.latent.wit-values.v1+json"
                       and payload["encoding"] == "base64" and len(payload["data"]) <= 128
                       and json.loads(base64.b64decode(payload["data"], validate=True)) == expected,
                       "counter-returned-wrong-values")

    def identity(self, command):
        fields = ("commandId", "attemptId", "key", "fingerprintSha256", "commit", "source", "outcome")
        encoded = json.dumps({key: command[key] for key in fields}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode()).hexdigest()

    def commit(self, selected):
        self.prepare(selected)
        original = {"selected": selected}
        for name in ("commit", "reject"):
            reply = self.execute(name)
            command = reply["command"]
            self.g.require(reply["replayed"] is False and command["metadataDurable"]
                           and command["applicationStateCommitted"] == (name == "commit")
                           and command["outcome"] == ("COMMAND_OUTCOME_COMMITTED" if name == "commit"
                                                       else "COMMAND_OUTCOME_REJECTED"),
                           "counter-first-delivery-disposition")
            self.check_value(reply["invocation"]["result"], name == "reject")
            original[name] = self.identity(command)
            if name == "commit":
                original["minimum"] = command["commit"]["committedVersion"]["data"]
        self.verify(original, "original")
        return original

    def verify(self, original, stage):
        selected = original["selected"]
        for name in ("commit", "reject"):
            command = self.lookup(selected, name)
            self.g.require(self.identity(command) == original[name], "original-counter-command-changed")
            self.check_value(command["retainedResult"], name == "reject")
        read = self.execute("query", original["minimum"])
        self.check_value(read["invocation"]["result"])
        self.g.require(read["invocation"]["publicationId"] == selected["publication"]
                       and read["invocation"]["componentDigest"] == selected["componentDigest"],
                       "counter-original-publication")
        namespace = self.call("state", "inspect", *self.authority(selected))["namespace"]
        self.g.require(namespace["commandCount"] == "2" and namespace["pendingEffectCount"] == "0"
                       and namespace["view"]["namespace"] == read["view"]["namespace"],
                       "counter-read-wrote-command")
        self.g.passed("retained-counter-commit-rejection-and-minimum-view-" + stage)

    def refuse_missing_checkpoint(self):
        """Keep the original store intact while the candidate checks an empty private sibling."""
        node = self.g.value(self.node)
        identity = None if self.plan.get("localDirectory") else self.g.service_identity()
        with tempfile.TemporaryDirectory(prefix="counter-check-", dir=node["dataDirectory"]) as name:
            path = Path(name)
            if identity is not None:
                os.chown(path, *identity)
            temporary = dict(node, state=dict(node["state"], checkpointRoot=name))
            self.replace_node(temporary)
            try:
                status, diagnostic = self.g.bootstrap(
                    self.plan, "preflight", "--retained-state", codes=None, identity=identity)
                self.g.require(status != 0 and diagnostic.get("diagnostic") ==
                               "retained-transaction-state-check-failed-use-original-release-and-recovery"
                               and not any(path.iterdir()), "missing-checkpoint-accepted-or-recreated")
            finally:
                self.replace_node(node)
        self.g.passed("refused-missing-checkpoint-without-initialization")

    def refuse_downgrade(self):
        node = self.g.value(self.node)
        reduced = {key: value for key, value in node.items() if key not in {"state", "budgetProfile"}}
        identity = None if self.plan.get("localDirectory") else self.g.service_identity()
        self.replace_node(reduced)
        try:
            status, diagnostic = self.g.bootstrap(self.plan, "preflight", codes=None, identity=identity)
            self.g.require(status != 0 and diagnostic.get("diagnostic") ==
                           "existing-transaction-storage-requires-state-configuration",
                           "incompatible-state-removal-was-accepted")
        finally:
            self.replace_node(node)
        self.g.passed("existing-state-prevents-silent-downgrade")
