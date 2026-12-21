"""Compile isolated probes in a disposable, already tested external bundle."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

from .plan import ROOT

SOURCES = ROOT / "benchmarks/performance/clients"


def build(work: Path):
    if sys.platform != "linux" or work.resolve().is_relative_to(ROOT):
        raise ValueError("use a disposable extracted client tree on Linux")
    env = dict(os.environ, GOTOOLCHAIN="local", GOWORK="off", GOENV="off",
               DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
               DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="true")
    env.pop("CARGO_TARGET_DIR", None)

    def check(language, *command):
        subprocess.run(command, cwd=work / language, check=True, timeout=600, env=env)

    def add(source, destination):
        with (work / destination).open("xb") as file:
            file.write((SOURCES / source).read_bytes())

    check("c", "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Iinclude",
          SOURCES / "c.c", "liblatent.a", "libnghttp2.a", "-o", "measure")
    (work / "go/cmd/measure").mkdir()
    add("go.go", "go/cmd/measure/main.go")
    check("go", "go", "build", "-mod=readonly", "-o", "measure", "./cmd/measure")
    add("typescript.mjs", "typescript/examples/measure.mjs")
    check("java", "javac", "--release", "25", "-cp", "latent-java-client.jar", "-d", ".", SOURCES / "Measure.java")
    add("rust.rs", "rust/sdk/rust/examples/client_measure.rs")
    check("rust", "cargo", "build", "--locked", "--offline", "-p", "latent-sdk", "--example", "client_measure")
    measure = work / "dotnet/measure"
    measure.mkdir()
    for name in ("OrderDraftEdit.csproj", "packages.lock.json"):
        shutil.copyfile(work / "dotnet/edit" / name, measure / name)
    add("Program.cs", "dotnet/measure/Program.cs")
    check("dotnet", "dotnet", "restore", "measure/OrderDraftEdit.csproj", "--locked-mode")
    check("dotnet", "dotnet", "build", "measure/OrderDraftEdit.csproj", "--no-restore", "--disable-build-servers")
    return {
        "rust": [work / "rust/target/debug/examples/client_measure"],
        "c": [work / "c/measure"],
        "typescript": ["node", work / "typescript/examples/measure.mjs"],
        "go": [work / "go/measure"],
        "java": ["java", "-cp", f"{work}/java:{work}/java/latent-java-client.jar", "Measure"],
        "dotnet": ["dotnet", work / "dotnet/measure/bin/Debug/net8.0/OrderDraftEdit.dll"],
    }
