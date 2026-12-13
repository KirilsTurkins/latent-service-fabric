"""Invoke the checkout or a source-matched developer binary from a private workspace."""
import hashlib
import json
import subprocess
import sys

from tools.phase2_operator_process import read_json, require
from tools.rust_capsule_project import ROOT


def identity(path):
    with path.open("rb") as source:
        return "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()


def frontend_identity(frontend):
    from tools.dev_distribution import frontend_files
    receipt = frontend / "build.json"
    build = read_json(receipt, 2 * 1024 * 1024)
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip()
    require(build.get("schemaVersion") == "latent.dev.frontend-build.v1"
            and build.get("target") == "linux-x86_64" and build.get("sourceCommit") == source
            and build.get("sourceDirty") is False, "stream-example-frontend-source")
    files = frontend_files(frontend)
    executable = "dist/latent-dev/latent-dev"
    require(files == build.get("files") and executable in files
            and files[executable]["sha256"] == build.get("frontendSha256"), "stream-example-frontend-inventory")
    return {"build": identity(receipt), "executable": files[executable]["sha256"], "source": source,
            "target": build["target"], "fileCount": len(files)}


class Operator:
    def __init__(self, frontend, work):
        self.commands = []
        self.options = {"cwd": ROOT}
        self.prefix = [sys.executable, "-B", "-m", "tools.outbound_stream_operator"]
        if frontend is not None:
            directory = work / "operator"
            directory.mkdir(mode=0o700)
            self.options = {"cwd": directory, "env": {"PATH": str(directory), "HOME": str(directory),
                                                      "LANG": "C.UTF-8"}}
            self.prefix = [str(frontend / "dist/latent-dev/latent-dev"), "stream-operator"]

    def __call__(self, command, *args, expected_refusal=()):
        result = subprocess.run([*self.prefix, command, *map(str, args)], capture_output=True, timeout=100,
                                **self.options)
        response = json.loads(result.stdout if result.returncode == 0 else result.stderr)
        if expected_refusal:
            require(command == "inspect" and result.returncode == 1 and not result.stdout
                    and set(response) == {"schemaVersion", "command", "status", "code", "uncertain"}
                    and response["schemaVersion"] == "latent.outbound-stream.operator.result.v1"
                    and response["status"] == "failed" and response["command"] == command
                    and response["uncertain"] is False and response["code"] in expected_refusal,
                    "stream-example-expected-plan-refusal")
            self.commands.append(command)
            return response["code"]
        require(result.returncode == 0 and response["status"] == "completed"
                and response["schemaVersion"] == "latent.outbound-stream.operator.result.v1"
                and response["command"] == command,
                "stream-example-operator-" + command + "-" + str(response.get("code", "failed")))
        self.commands.append(command)
        return response["result"]
