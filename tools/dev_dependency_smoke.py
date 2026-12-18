"""Run the offline project transfer against the built developer executable."""
import json
from pathlib import Path
import subprocess

from tools import application_dependencies as capture
from tools.dev_workflow.common import HOST_ABI, digest, encode, require


def exercise(command: list[str], root: Path, environment: dict) -> dict:
    source, library, destination = root / "application", root / "external", root / "offline"
    (source / "src").mkdir(parents=True)
    (library / "src").mkdir(parents=True)
    (library / "Cargo.toml").write_bytes(b'[package]\nname = "outside"\nversion = "1.0.0"\n')
    (library / "src/lib.rs").write_bytes(b'pub fn value() -> u32 { 42 }\n')
    (source / "src/lib.rs").write_bytes(b'pub fn answer() -> u32 { outside::value() }\n')
    (source / "src/.env").write_bytes(b"excluded-from-transfer")
    (source / "Cargo.lock").write_bytes(b'version = 4\n[[package]]\nname = "outside"\nversion = "1.0.0"\n')
    descriptor = {
        "schemaVersion": "latent.dev.project.v1", "name": "sample", "tenant": "examples",
        "service": "examples/sample", "language": "rust", "hostAbi": HOST_ABI,
        "template": {"ownerIssue": 544, "revision": "a" * 40, "sha256": "sha256:" + "b" * 64},
        "inputRoots": ["src"], "exclude": [],
        "build": {"argv": ["cargo", "build", "--locked"], "workingDirectory": "src", "outputRoot": "output",
                  "tools": [{"name": "cargo", "path": "bin/cargo", "version": "1.97.1", "sha256": "sha256:" + "c" * 64}],
                  "target": "wasm-component", "hostTargets": ["linux-x86_64"], "timeoutSeconds": 300,
                  "maximumOutputBytes": 4096},
        "artifacts": {"component": "output/capsule.wasm", "capsule": "output/capsule.json",
                      "contracts": "output/contracts.json", "deployment": "output/deployment.json",
                      "packageSource": "output/package-source.json", "packageRoot": "output/package"},
        "scenarios": ["src/tests.json"]}
    (source / "latent.project.json").write_bytes(encode(descriptor))
    manifest = {"formatVersion": 1, "language": "rust", "selection": {}, "nativeLocks": ["Cargo.lock"],
                "artifacts": [{"id": "outside@1.0.0", "role": "application", "format": "directory",
                               "mount": "dependencies/outside", "source": {"path": "../external"},
                               "dependencies": [], "metadata": {}}], "transformations": []}
    (source / capture.MANIFEST).write_bytes(encode(manifest))
    lock = encode(capture.capture(source))
    (source / capture.LOCK).write_bytes(lock)
    library.rename(root / "retained-originals")

    def invoke(project, *options, status=0):
        observation = subprocess.run([*command, "dev", "dependencies", "--project", str(project),
                                      "--expect-lock", digest(lock), *options],
                                     cwd=root, env=environment, capture_output=True, timeout=30)
        require(observation.returncode == status and not observation.stderr
                and len(observation.stdout) <= 8192, "frontend-dependency-transfer-command")
        return json.loads(observation.stdout)

    copied = invoke(source, "--copy-to", str(destination))["result"]
    source.rename(root / "retained-application")
    offline = invoke(destination, "--expect-snapshot", copied["snapshot"])["result"]
    require(copied == {**offline, "copied": True, "trustRequired": True}
            and offline["capture"]["lockDigest"] == digest(lock) and offline["artifactCount"] == 1
            and not (destination / "src/.env").exists(), "frontend-offline-copy-mismatch")
    (destination / "src/lib.rs").write_bytes(b"pub fn answer() -> u32 { 0 }\n")
    changed = invoke(destination, "--expect-snapshot", copied["snapshot"], status=2)
    require(changed["code"] == "project-snapshot-identity-mismatch" and changed["uncertain"] is False,
            "frontend-project-drift-not-refused")
    (destination / "Cargo.lock").write_bytes(b"changed")
    rejected = invoke(destination, status=2)
    require(rejected["code"] == "dependency-native-lock-drift" and rejected["uncertain"] is False,
            "frontend-dependency-drift-not-refused")
    return {"snapshot": offline["snapshot"], "lock": digest(lock), "refusal": rejected["code"]}
