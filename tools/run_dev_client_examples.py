#!/usr/bin/env python3
"""Compile and load the six client-only examples from an extracted candidate."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.dev_workflow import bundle, external_client, paths
from tools.dev_workflow.common import decode, encode, require
from tools.owned_test_process import run_owned

ROOT = Path(__file__).resolve().parents[1]


def examples(work):
    return {
        "c": [work / "c/order-draft-recovery"],
        "go": [work / "go/order-draft-recovery"],
        "dotnet": ["dotnet", work / "dotnet/bin/Debug/net8.0/OrderDraftRecovery.dll"],
        "java": ["java", "-cp", work / "java/latent-java-client.jar", "dev.latent.sdk.examples.OrderDraftRecovery"],
        "typescript": ["node", work / "typescript/examples/order-draft-recovery.mjs"],
        "rust": [work / "rust/target/debug/examples/order_draft_recovery"],
    }


def compile_examples(work: Path, cache: Path):
    # All builds start outside the source tree. No project references may
    # resolve against an ambient Cargo workspace or shared target directory.
    env = dict(os.environ, GOTOOLCHAIN="local", GOWORK="off", GOENV="off",
               DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    env.pop("CARGO_TARGET_DIR", None)

    def check(language, *command):
        print(f"Building {language} client from bundle", flush=True)
        subprocess.run(command, cwd=work / language, check=True, timeout=600, env=env)

    check("c", "cc", "-std=c11", "-Iinclude", "examples/order_draft_recovery.c",
          "liblatent.a", "libnghttp2.a", "-o", "order-draft-recovery")
    check("go", "go", "build", "-mod=readonly", "-o", "order-draft-recovery", "./cmd/order-draft-recovery")
    check("java", "java", "FetchDependencies.java", "--from=" + str(cache))
    check("typescript", "npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund")
    check("dotnet", "dotnet", "restore", "--locked-mode")
    check("dotnet", "dotnet", "build", "--no-restore", "--disable-build-servers")
    check("rust", "cargo", "build", "--locked", "--offline", "-p", "latent-sdk", "--example", "order_draft_recovery")
    results = {}
    for language, command in examples(work).items():
        result = run_owned(list(map(str, command)), cwd=work / language, timeout=30, maximum=65536, env=env)
        require(result.cleaned and result.returncode in (1, 2, 64) and b"Usage:" in result.output
                and b"--verify-expired" in result.output, "client-example-entry-point-" + language)
        results[language] = "usage"
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    output = args.output.absolute()
    require(not output.resolve().is_relative_to(ROOT), "client-examples-outside-repository")
    source = args.candidate.absolute()
    manifest = decode(paths.read(source, "developer-bundle.json", bundle.MAX_MANIFEST), bundle.MAX_MANIFEST)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=30).strip()
    selected = bundle.manifest(manifest, target="linux-x86_64", version=manifest["version"], commit=commit)
    bundle.extract(source, selected, output)
    index = external_client.index_entry(selected)
    for language in external_client.LANGUAGES:
        external_client.select(output, selected, index["sha256"], language)
    results = compile_examples(output / "clients", ROOT / "sdk/java-client/build/deps")
    print(encode({"sourceCommit": commit, "examples": results, "indexSha256": index["sha256"],
                  "archive": selected["archive"], "nodeExecution": False}).decode(), end="")


if __name__ == "__main__":
    main()
