"""An installed Echo and immediately durable counter for independent SDKs."""
import json

from .plan import file_id


def publish(example, signed, operations):
    receipt = operations.call(
        "release", "publish-package", signed / "package", "--evidence", signed / "evidence/index.json",
        "--operation-id", "publish-echo", "--expected-generation", "0")["release"]
    if receipt["digest"] != file_id(example / "echo-capsule.wasm"):
        raise ValueError("signed Echo changed")
    return receipt


def deploy(example, receipt, operations):
    spec = json.loads((example / "deployment.json").read_bytes())
    name = "client-echo"
    spec["metadata"]["name"] = name
    spec["spec"].update(release=receipt["digest"], publication=receipt["publication"]["id"])
    snapshot = operations.call("deployment", "get", name, "--operation-snapshot", codes=(6,))
    operations.call("deployment", "apply", operations.record("echo-deployment", spec),
                    "--operation-id", "deploy-echo", "--expected-generation", "0",
                    "--expected-state-version", snapshot["stateVersion"])
