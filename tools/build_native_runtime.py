#!/usr/bin/env python3
"""Build an unsigned native release candidate from one exact clean commit."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys
import tempfile
import tomllib
import traceback

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import native_profile
from tools.native_counter import assets as counter_assets
from tools.native_upgrade_candidate import Upgrade
from tools.native_runtime import files, verify
from tools.native_runtime.common import InstallError, document, encode, execute, require
from tools.native_runtime_build import assemble, dependency_inventory, elf_identity

ROOT = Path(__file__).resolve().parents[1]


def check_counter_inputs(assets, run):
    """Use the operator binary and the exact files selected for this distribution."""
    def sample(name):
        return assets["examples/counter/" + name]

    command = [str(assets["bin/latent"]), "--phase4", "--output", "json", "validate", "deployment",
               str(sample("deployment.json")), "--capsule", str(sample("capsule.json")),
               "--component", str(sample("component.wasm")),
               "--transaction-binding", str(sample("transaction-binding.json")),
               "--binding", "native-counter", "--namespace", "transactional-aggregate",
               "--state-schema", str(sample("state-schema.json"))]
    reply = document(run(command, maximum=65536, stdout_only=True), 65536)
    require(reply.get("category") == "success" and reply.get("requestDispatched") is False
            and reply.get("data") == {
                "kind": "Deployment", "valid": True, "capsuleChecked": True,
                "componentDigest": "sha256:" + files.digest(sample("component.wasm")),
                "transactionBinding": {
                    "companionDigest": "sha256:" + files.digest(sample("transaction-binding.json")),
                    "stateSchema": "sha256:" + files.digest(sample("state-schema.json")),
                    "operations": 2}},
            "native-counter-deployment-inputs")


def renderer_contract(response: dict) -> bytes:
    """Canonical output of the packaged CLI, independent of the build workspace."""
    profile = response.get("data")
    require(response.get("category") == "success" and isinstance(profile, dict)
            and set(profile) == {"profile", "profileDigest", "maximumRendererBytes"}
            and profile["profile"] == "angular-ssr-component-v1"
            and isinstance(profile["profileDigest"], str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", profile["profileDigest"])
            and profile["maximumRendererBytes"] == str(32 * 1024 * 1024),
            "native-angular-renderer-contract-required")
    return encode(profile)


def build(arguments) -> dict:
    require(sys.platform == "linux" and platform.machine() == "x86_64", "native-linux-x86_64-build-required")
    require('VERSION_ID="24.04"' in files.read(Path("/usr/lib/os-release"), 8192).decode(),
            "ubuntu-24.04-build-required")
    toolchain = tomllib.loads((ROOT / "rust-toolchain.toml").read_text())["toolchain"]["channel"]
    baseline = tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
    workspace = tomllib.loads((ROOT / "Cargo.toml").read_text())
    require(arguments.version == workspace["workspace"]["package"]["version"], "release-version-must-match-source")
    pair = Upgrade.parse(arguments.upgrade_from, arguments.commit) if arguments.upgrade_from else None
    require(not verify.upgrade_version(arguments.version), "reserved-native-candidate-version")
    require(pair is None or not arguments.development_test_node, "separate-native-test-profiles-required")
    package_version = pair.package_version(arguments.version, arguments.commit) if pair else arguments.version
    require(toolchain == baseline["rust"]["toolchain"], "toolchain-baseline-mismatch")
    output = files.absolute(arguments.output)
    require(output.is_relative_to(ROOT / "target") and output != ROOT / "target", "build-output-must-be-under-own-target")
    environment = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "C.UTF-8", "LC_ALL": "C",
                   "TZ": "UTC", "CARGO_TERM_COLOR": "never", "CARGO_INCREMENTAL": "0",
                   "CARGO_TARGET_DIR": str(ROOT / "target/native-build"), "CARGO_BUILD_JOBS": "2",
                   "CARGO_PROFILE_RELEASE_DEBUG": "0", "CARGO_PROFILE_RELEASE_STRIP": "debuginfo",
                   "RUSTFLAGS": "-C target-cpu=x86-64"}

    def run(command, timeout=60, maximum=1_048_576, stdout_only=False):
        status, captured = execute(command, timeout=timeout, maximum=maximum, cwd=str(ROOT), environment=environment,
                                   stdout_only=stdout_only)
        if status != 0:
            (ROOT / "target").mkdir(exist_ok=True)
            files.replace(ROOT / "target/native-build-failure.txt", captured[-65536:])
        require(status == 0, "native-build-command-failed-" + Path(command[0]).name)
        return captured

    commit = run(["git", "rev-parse", "HEAD"]).decode().strip()
    require(verify.SOURCE.fullmatch(arguments.commit) and arguments.commit == commit, "exact-source-commit-required")
    require(not run(["git", "status", "--porcelain", "--untracked-files=all"]).strip(), "clean-reviewed-source-required")
    epoch = int(run(["git", "show", "-s", "--format=%ct", "HEAD"]).decode())
    environment["SOURCE_DATE_EPOCH"] = str(epoch)
    compiler = run(["rustc", "+" + toolchain, "--version", "--verbose"]).decode()
    require(f"release: {toolchain}\n" in compiler and f"host: {verify.TARGET}\n" in compiler, "actual-toolchain-identity-mismatch")
    wasm_tools = run(["wasm-tools", "--version"]).decode().strip()
    require(re.fullmatch(r"wasm-tools " + re.escape(baseline["contracts"]["wasm-tools"])
                         + r"(?: \([^()\r\n]{1,128}\))?", wasm_tools),
            "pinned-wasm-tools-required")
    build_command = ["cargo", "+" + toolchain, "build", "--locked", "--release", "--target", verify.TARGET,
                     "-p", "latent", "-p", "latentd", "-p", "latent-wasmtime", "-p", "latent-packaging",
                     "--example", "capsule_contracts",
                     "--bin", "latent", "--bin", "latentd", "--bin", "latent-aot-compiler"]
    feature_arguments = ["--features", "latentd/development-test-node"] if arguments.development_test_node else []
    build_command.extend(feature_arguments)
    started = datetime.now(timezone.utc).isoformat()
    print('{"nativeBuildStage":"maintained-echo"}', flush=True)
    run([sys.executable, "tools/build_echo_capsule.py"], timeout=1800, maximum=2_097_152)
    profile_build = native_profile.build(run, environment, toolchain, build_command, commit, feature_arguments)
    binary_root = Path(environment["CARGO_TARGET_DIR"]) / verify.TARGET / "release"
    materialized = Path(tempfile.mkdtemp(prefix="native-bundle-inputs-", dir=ROOT / "target"))
    assets = {}
    for name in ("latent", "latentd", "latent-aot-compiler"):
        require((binary_root / name).is_file() and not (binary_root / name).is_symlink(), "build-output-not-regular")
        shutil.copyfile(binary_root / name, materialized / name)
        assets["bin/" + name] = materialized / name
    print('{"nativeBuildStage":"elf-and-identity"}', flush=True)
    dependencies = sorted({dependency for path in assets.values() for dependency in elf_identity(path, run)})
    print(json.dumps({"nativeBuildStage": "observed-elf-dependencies", "dynamicDependencies": dependencies}), flush=True)
    abi = document(files.read(ROOT / "wit/host-abi-phase3-v5.json"))
    transaction_abi_path = ROOT / verify.TRANSACTION_ABI_PATH
    transaction_abi = document(files.read(transaction_abi_path))
    require(transaction_abi["id"] == verify.TRANSACTION_ABI
            and transaction_abi["wasmtimeVersion"] == abi["wasmtimeVersion"], "transaction-runtime-engine-mismatch")
    lock = tomllib.loads((ROOT / "Cargo.lock").read_text())
    redb = [item["version"] for item in lock["package"] if item["name"] == verify.TRANSACTION_STORE["engine"]]
    require(len(redb) == 1, "one-native-transaction-engine-required")
    identity = {"version": package_version, "sourceCommit": commit, "target": verify.TARGET,
                "toolchain": {"rust": toolchain, "lockSha256": files.digest(ROOT / "Cargo.lock")},
                "engine": {"wasmtimeVersion": abi["wasmtimeVersion"], "hostAbiProfile": abi["id"],
                           "compilerSha256": files.digest(assets["bin/latent-aot-compiler"]),
                           "dynamicDependencies": dependencies,
                           "transactionState": {
                               "hostAbiProfile": transaction_abi["id"], "hostAbiDigest": transaction_abi["digest"],
                               "abiFileSha256": files.digest(transaction_abi_path),
                               "store": {**verify.TRANSACTION_STORE, "engineVersion": redb[0]},
                           }}}
    if arguments.development_test_node:
        identity["developmentTest"] = dict(verify.DEVELOPMENT_TEST)
    for name in ("echo-capsule.wasm", "capsule.json", "contracts.json", "deployment.json", "input.json"):
        assets["examples/echo/" + name] = Path(environment["CARGO_TARGET_DIR"]) / "capsules/echo" / name
    for name, source in (("echo", "examples/echo-contract/wit/echo.wit"),
                         ("context", "wit/platform/context/package.wit"), ("log", "wit/platform/log/package.wit")):
        assets["examples/echo/wit/" + name + ".wit"] = ROOT / source
    print('{"nativeBuildStage":"maintained-counter"}', flush=True)
    counter_command = [sys.executable, "-m", "tools.native_counter", "--contracts",
                       str(binary_root / "examples/capsule_contracts"), "--root", str(materialized / "counter")]
    run(counter_command, timeout=1800, maximum=2_097_152)
    assets.update(counter_assets(materialized / "counter/package"))
    for name in ("LICENSE", "NOTICE"):
        assets[name] = ROOT / name
    assets["bin/latent"].chmod(0o700)
    check_counter_inputs(assets, run)
    profile = run([str(assets["bin/latent"]), "--output", "json", "package", "renderer-profile"],
                  maximum=65536, stdout_only=True)
    renderer = materialized / "angular-renderer.json"
    files.create(renderer, renderer_contract(document(profile, 65536)))
    assets[verify.ANGULAR_CONTRACT] = renderer
    # Let independently distributed applications compare the entire wire
    # descriptor, including the preparation profile, before first use.
    client_contract = "sdk/profile/transaction-client-contract.json"
    for name in sorted(verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH, client_contract}):
        assets[name] = ROOT / name
    assets.update({"systemd/lsf.service": ROOT / "packaging/linux/lsf.service",
                   "INSTALL.md": ROOT / "packaging/linux/INSTALL.md",
                   "config/local-experimental-v1.json": ROOT / "packaging/linux/local-experimental-v1.json",
                   "config/external-capsule-v1.json": ROOT / "packaging/linux/external-capsule-v1.json"})
    print('{"nativeBuildStage":"dependency-and-license-inventory"}', flush=True)
    metadata = json.loads(run(["cargo", "+" + toolchain, "metadata", "--locked", "--format-version", "1",
                               "--filter-platform", verify.TARGET, *feature_arguments], maximum=16_777_216, stdout_only=True))
    license_policy = document(files.read(ROOT / "packaging/linux/license-sources.json"))
    sbom, licenses = dependency_inventory(metadata, lock, commit, epoch, license_policy)
    require(any(package["name"] == "redb" and package["versionInfo"] == redb[0]
                for package in sbom["packages"]), "transaction-engine-missing-from-native-sbom")
    assets.update(licenses)
    counter_project = materialized / "counter/project"
    counter_lock = counter_project / "Cargo.lock"
    counter_metadata = json.loads(run(["cargo", "+" + toolchain, "metadata", "--locked", "--format-version", "1",
                                       "--manifest-path", str(counter_project / "Cargo.toml"),
                                       "--filter-platform", "wasm32-unknown-unknown"], maximum=4_194_304, stdout_only=True))
    counter_sbom, counter_licenses = dependency_inventory(
        counter_metadata, tomllib.loads(counter_lock.read_text()), commit, epoch, license_policy,
        root_names=frozenset({"native-counter"}))
    counter_sbom["name"] = "LSF native counter guest dependency inventory"
    counter_sbom["documentNamespace"] += "/counter"
    for name, path in counter_licenses.items():
        require(name not in licenses or files.digest(licenses[name]) == files.digest(path),
                "different-license-bytes-for-shared-package")
        assets[name] = path
    counter_inventory = materialized / "counter.spdx.json"
    files.create(counter_inventory, encode(counter_sbom))
    assets["examples/counter/sbom.spdx.json"] = counter_inventory
    assets["examples/counter/Cargo.lock"] = counter_lock
    assets["licenses/sources.json"] = ROOT / "packaging/linux/license-sources.json"
    provenance = {"_type": "https://in-toto.io/Statement/v1", "predicateType": "https://slsa.dev/provenance/v1",
                  "subject": [{"name": name, "digest": {"sha256": files.digest(path)}}
                              for name, path in sorted(assets.items())
                              if name.startswith(("bin/", "examples/echo/", "examples/counter/", "schemas/"))
                              or name in {verify.TRANSACTION_ABI_PATH, verify.ANGULAR_CONTRACT, client_contract}],
                  "predicate": {"buildDefinition": {"buildType": "https://github.com/KirilsTurkins/latent-service-fabric/native-build/v1",
                  "externalParameters": {"version": package_version, "sourceCommit": commit, "target": verify.TARGET},
                  "internalParameters": {"rustc": compiler, "wasmTools": wasm_tools,
                                         "command": build_command, "rustflags": profile_build["rustflags"],
                                         "profile": profile_build,
                                         "guestBuild": "python3 -m tools.native_counter",
                                         "hostKernel": platform.release(), "distribution": "ubuntu-24.04",
                                         "crossHostReproducibilityTested": False},
                  "resolvedDependencies": [{"uri": "git+https://github.com/KirilsTurkins/latent-service-fabric",
                                            "digest": {"gitCommit": commit}},
                                           {"uri": "Cargo.lock", "digest": {"sha256": identity["toolchain"]["lockSha256"]}},
                                           {"uri": "examples/counter/Cargo.lock",
                                            "digest": {"sha256": files.digest(counter_lock)}}]},
                  "runDetails": {"builder": {"id": "lsf-native-runtime-builder-v1-observed-local-build"},
                                 "metadata": {"startedOn": started, "finishedOn": datetime.now(timezone.utc).isoformat()}}}}
    compatibility = document(files.read(ROOT / "packaging/linux/compatibility.json"))
    if pair:
        compatibility["upgradeFrom"] = [pair.identity()]
        parameters = provenance["predicate"]["buildDefinition"]["externalParameters"]
        parameters.update(workspaceVersion=arguments.version, candidatePredecessor=pair.identity(),
                          candidateRun=pair.run, releaseAuthority=False)
    require(not run(["git", "status", "--porcelain", "--untracked-files=all"]).strip(), "source-changed-during-build")
    print('{"nativeBuildStage":"bounded-native-archive"}', flush=True)
    manifest = assemble(output, ROOT, identity, assets, compatibility, provenance, sbom, epoch)
    require(run(["git", "rev-parse", "HEAD"]).decode().strip() == commit
            and not run(["git", "status", "--porcelain", "--untracked-files=all"]).strip(), "source-changed-during-assembly")
    staging = output / "artifact-check"
    staging.mkdir(mode=0o700)
    from tools.native_runtime.archive import check_tree, extract
    with files.regular(output / manifest["archive"]["name"]) as descriptor:
        extract(descriptor, staging, manifest["files"])
    check_tree(staging, manifest["files"])
    files.remove_tree(staging, maximum=8192)
    # Retire the isolated SDK project and its Cargo target separately from the
    # small, fixed native executable and inventory set.
    files.remove_tree(materialized / "counter", maximum=4096)
    files.remove_tree(materialized, maximum=16)
    return {"schemaVersion": "latent.native-build-result.v1", "version": package_version, "sourceCommit": commit,
            "archiveSha256": manifest["archive"]["sha256"], "signed": False, "published": False,
            "cleanVmValidated": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--upgrade-from", default="", metavar="RUN:COMMIT:VERSION:ARCHIVE_SHA256",
                        help="Build a distinct, nonpublishing candidate for a pinned VM predecessor")
    parser.add_argument("--development-test-node", action="store_true",
                        help="Nonpublishing candidate for disposable rootless test nodes; never a runtime release")
    arguments = parser.parse_args()
    try:
        result = build(arguments)
    except (InstallError, OSError, ValueError, TypeError, KeyError) as error:
        frames = [{"file": Path(frame.filename).name, "line": frame.lineno, "function": frame.name}
                  for frame in traceback.extract_tb(error.__traceback__)[-5:]]
        failure = {"buildFailed": True, "diagnostic": str(error) if isinstance(error, InstallError) else "build-prerequisite-failure",
                   "exceptionType": type(error).__name__, "frames": frames}
        (ROOT / "target").mkdir(exist_ok=True)
        files.replace(ROOT / "target/native-build-failure.json", json.dumps(failure).encode())
        print(json.dumps(failure), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
