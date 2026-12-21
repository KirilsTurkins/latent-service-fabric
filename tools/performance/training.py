"""Train an instrumented native node on the maintained self-test capsule."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import secrets
import tempfile

from tools import run_optimization_benchmarks as harness
from tools.optimization_runner import fixtures
from tools.optimization_runner.processes import OwnedProcess


def train(binary: Path, control: Path, echo: Path, folder: Path, raw: Path):
    # This input is built directly from the same source. No installed state,
    # credentials, production data or benchmark fixtures enter the profile.
    token = secrets.token_urlsafe(32)
    config = folder / "node.json"
    settings = fixtures.node_configuration(folder / "data")
    settings.update(engine={"optimization": "fast-compile"},
                    credentials=[{"token": token, "subject": "image-builder", "tenant": "examples",
                                  "role": "operator"}], shutdownGraceMillis=5000)
    fixtures.write(config, settings)
    config.chmod(0o600)
    env = dict(os.environ, LLVM_PROFILE_FILE=str(raw))
    node = OwnedProcess([str(binary), "serve", "--config", str(config)], folder / "serve.log",
                        "profile-training", 180, harness.ROOT, env=env)
    try:
        address = harness.endpoint(node.ready())
        client = fixtures.cli_config(folder, address, "operator.json", tenant="examples", token=token)
        harness.ready_node(control, client, folder, "build")
        release = harness.cli(control, client, [
            "release", "publish", "--manifest", str(echo / "capsule.json"),
            "--component", str(echo / "echo-capsule.wasm"), "--contracts", str(echo / "contracts.json"),
        ], folder / "publish.log")["data"]["release"]
        publication = release["publication"]["id"]
        deployment = json.loads((echo / "deployment.json").read_bytes())
        deployment["spec"]["publication"] = publication
        fixtures.write(folder / "deployment.json", deployment)
        harness.cli(control, client, ["deployment", "apply", str(folder / "deployment.json")], folder / "deploy.log")
        for i in range(64):
            activation = f"package-input-{i}"
            value = "self-test-" + "x" * (7, 107, 1024, 4072)[i % 4]
            path = folder / f"payload-{i}.json"
            fixtures.write(path, [value])
            data = harness.cli(control, client, [
                "invoke", "--service", "examples/echo", "--contract", "examples:echo/api@0.1.0",
                "--function", "echo", "--input", str(path), "--activation-id", activation,
                "--cpu-fuel", "1000000", "--memory-bytes", "4194304", "--log-bytes", "16384",
                "--wall-time-ms", "5000", "--rpc-timeout-ms", "5000",
            ], folder / f"response-{i}.log")["data"]
            body = base64.b64decode(data["payload"]["data"], validate=True)
            if (data["activationId"] != activation or data["resolvedRevision"]["publicationId"] != publication
                    or json.loads(body) != [{"ok": value}]):
                raise ValueError("incomplete build workload")
        node.stop()
    finally:
        node.close()


if __name__ == "__main__":
    import sys

    binaries, package, temporary = map(Path, sys.argv[1:])
    # Redirect the helper's instrumentation away from the node's sole sample.
    # No user-selectable profile is imported into the consuming compiler.
    os.environ["LLVM_PROFILE_FILE"] = os.devnull
    # Avoid inheriting ACLs from a hosted checkout into a live node's data.
    # Only the compiler output belongs in the build tree.
    with tempfile.TemporaryDirectory(prefix="latent-training-", dir="/tmp") as private:
        train(binaries / "latentd", binaries / "latent", package, Path(private), temporary / "node.profraw")
