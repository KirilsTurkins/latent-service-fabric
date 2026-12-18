#!/usr/bin/env python3
"""Build the external recovery probes using prepared SDK dependencies on Linux."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.owned_test_process import run_owned
from tools.phase4_client_probes import probes
from tools.rust_capsule_project import fresh

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ("lost_response", "lost_rejection", "scope", "management")


def build(workspace, c_build, destination):
    sdk = workspace / "sdk"
    if sys.platform != "linux" or not all(path.is_absolute() for path in (workspace, c_build, destination)):
        raise ValueError("use-absolute-client-build-paths-on-linux")
    output = fresh(destination)
    (output / "sdk").symlink_to(sdk, target_is_directory=True)

    def checked(stage, command, *, cwd=workspace):
        result = run_owned(list(map(str, command)), cwd=cwd, timeout=600, maximum=8 * 1024 * 1024,
                           separate_stderr=True)
        if result.returncode or not result.cleaned:
            raise ValueError("external-client-build-failed-" + stage)
        return result.output

    rust = checked("rust", ["cargo", "test", "--locked", "-p", "latent-sdk", "--no-run", "--message-format=json",
                            *[arg for name in (*PROGRAMS, "stale_query") for arg in ("--test", "phase4_real_" + name)]])
    for line in rust.splitlines():
        item = json.loads(line)
        if item.get("executable") and item["target"]["name"].startswith("phase4_real_"):
            name = item["target"]["name"].removeprefix("phase4_real_")
            shutil.copyfile(item["executable"], output / ("rust-" + name))
            (output / ("rust-" + name)).chmod(0o700)

    checked("go", ["go", "test", "-c", "./transport", "-o", output / "go-tests"], cwd=sdk / "go")
    for name in PROGRAMS:
        includes = (sdk / "c/include", sdk / "c/src", c_build / "generated", c_build / "deps/nanopb",
                    c_build / "deps/nghttp2/lib/includes", c_build / "deps/nghttp2/lib")
        checked("c-" + name, ["cc", "-std=c17", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
                               *["-I" + str(path) for path in includes], sdk / ("c/tests/phase4_real_" + name + ".c"),
                               c_build / "liblatent.a", c_build / "libnghttp2.a", "-pthread", "-o", output / ("c-" + name)])

    checked("typescript", ["npm", "run", "build"], cwd=sdk / "typescript-client")
    java = sdk / "java-client"
    classpath = checked("classpath", [sys.executable, "-B", java / "tools/build.py", "classpath"])
    (output / "java-classpath").write_bytes(classpath)
    sources = java / "src/transportTest/java/dev/latent/sdk/transport"
    (output / "java").mkdir(mode=0o700)
    checked("java", ["javac", "--release", "25", "-encoding", "UTF-8", "-cp", classpath.decode().strip(),
                     "-d", output / "java", *sorted(sources.glob("Phase4*.java"))])
    for suffix in ("LostResponse", "LostRejection", "Scope"):
        project = sdk / "dotnet" / ("Latent.Sdk.Phase4Real" + suffix)
        checked("dotnet-restore-" + suffix, ["dotnet", "restore", project, "--locked-mode"])
        checked("dotnet-build-" + suffix, ["dotnet", "build", project, "--no-restore", "--disable-build-servers"])
    (output / "probes.json").write_text(json.dumps(probes(output), sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT)
    parser.add_argument("--c-build", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    build(args.workspace, args.c_build or args.workspace / "target/c-sdk", args.output)
