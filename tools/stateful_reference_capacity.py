"""Stopped-node quota checks for the held Order Draft workload."""
from pathlib import Path
import tempfile
import time

from tools.java_transaction_qualification.recovery import report, require_success
from tools.phase2_operator_process import Process, require, write_json
from tools.stateful_reference_pressure import EFFECT_BYTES, RESERVED_PER_EFFECT


def charges(raw, backend, commits, aborts):
    envelope = report(raw)
    require(envelope["schemaVersion"] == "latent.native-transaction-recovery.v2"
            and envelope["operationSucceeded"] and envelope["catalogsRetired"], "pressure-retired-inspection")
    result = require_success(envelope)
    require(result["action"] == "inspect-retained-capacity" and result["tenant"] == "examples"
            and result["namespace"] == "order-drafts-" + backend.entity and result["incarnation"] == 1,
            "pressure-scoped-capacity")
    value = result["retainedCapacity"]
    used = commits * 2 * RESERVED_PER_EFFECT
    require(value["status"] == "accounted" and value["resultRows"]["used"] == commits + aborts
            and value["effectRows"]["used"] == commits * 2
            and value["effectBytes"] == {"used": used, "limit": EFFECT_BYTES, "remaining": EFFECT_BYTES - used},
            "pressure-durable-usage")
    return result


def inspect(client, binary, config, token, users, expected):
    require(client.node is None, "pressure-stopped-installation")
    alice, = (user for user in users if user["subject"] == "alice")
    first = expected[0]
    for name, secret, (backend, _current, commits, aborts) in (
            ("application", alice["token"], first), ("alice", token, first), ("bob", token, expected[1])):
        time.sleep(6)
        client.cancellation.check()
        path = client.directory / ("capacity-" + name + "-request.json")
        write_json(path, {"publication": backend.publication, "request": {"action": "inspect-retained-capacity"}})
        with tempfile.TemporaryDirectory(dir=client.directory) as protected:
            credential = Path(protected) / "credential"
            credential.write_bytes(secret.encode("ascii"))
            credential.chmod(0o600)
            command = [str(binary), "transaction-recovery", "--config", str(config), "--tenant", "examples",
                       "--credential-file", str(credential), "--request-file", str(path)]
            began = time.monotonic_ns()
            process = Process(command, config.parent, client.environment, client.cancellation)
            try:
                result = process.complete(min(client.deadline, time.monotonic() + 90))
            finally:
                process.close()
            elapsed = time.monotonic_ns() - began
        if name == "application":
            require(result.returncode == 1 and not result.stdout
                    and b"native-operator-recovery-refused" in result.stderr, "pressure-application-access")
            observed = {"refused": True}
        else:
            require(result.returncode == 0, "pressure-capacity-command")
            observed = charges(result.stdout, backend, commits, aborts)
        write_json(client.directory / ("capacity-" + name + ".json"),
                   {"elapsedNanos": elapsed, "result": observed})
