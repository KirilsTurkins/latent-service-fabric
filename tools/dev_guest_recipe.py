#!/usr/bin/env python3
"""Typed controller adapter around maintained language-owned authoring recipes."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import sys

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_process import BuildProcessError, run_bounded
from tools.build_process_signals import owned_cancellation
from tools.dev_guest_tools import ZIG_VERSION, linker, stage_registry, unpack_zig
from tools.dev_workflow.common import encode, require, sha


def diagnostics(output: Path, language: str) -> None:
    """Forward Cargo's primary source diagnostics, not arbitrary retained logs."""
    if language == "c":
        c_diagnostics(output)
        return
    if language in {"java", "dotnet", "go", "typescript"}:
        from tools.dev_managed_tools import diagnostics as managed_diagnostics
        managed_diagnostics(output, language)
        return
    for record in cargo_diagnostics(output):
        sys.stderr.buffer.write(record)


def cargo_diagnostics(output: Path):
    """Project bounded Cargo output first so warnings and explanations cannot hide errors."""
    from tools.dev_workflow.diagnostics import MAX_DIAGNOSTICS, cargo_locations
    from tools.dev_workflow import paths
    from tools.dev_workflow.common import DevError
    import io

    errors, warnings = {}, {}
    # Cargo runs with a 4 MiB output limit per command. Keep the existing,
    # smaller per-record and total limits on the compiler adapter's stderr.
    for path in sorted((output / "logs").glob("*-compile.stdout.txt")):
        try:
            data = paths.read(path.parent, path.name, 4 * 1024 * 1024)
        except (DevError, OSError):
            continue
        with io.BytesIO(data) as source:
            for raw in source:
                if len(raw) > 256 * 1024:
                    continue
                try:
                    value = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(value, dict) or value.get("reason") != "compiler-message":
                    continue
                for name, line, column, level, code, message in cargo_locations(value.get("message")):
                    selected = errors if level == "error" else warnings
                    if len(selected) >= MAX_DIAGNOSTICS:
                        continue
                    candidate = Path(name)
                    if candidate.is_absolute():
                        try:
                            candidate = candidate.relative_to(output.parent / "app")
                        except ValueError:
                            continue
                    try:
                        relative = paths.relative(candidate.as_posix())
                    except DevError:
                        continue
                    span = dict(file_name=relative, is_primary=True, line_start=line, column_start=column)
                    record = encode(dict(reason="compiler-message", message=dict(
                        level=level, code={"code": code}, spans=[span], message=message)))
                    if len(record) <= 16384:
                        selected[record] = None
    remaining = 128 * 1024
    for i, record in enumerate((*errors, *warnings)):
        if i >= MAX_DIAGNOSTICS or len(record) > remaining:
            return
        remaining -= len(record)
        yield record


def c_diagnostics(output: Path) -> None:
    from tools.dev_workflow import paths
    from tools.dev_workflow.common import decode
    if not (output / "diagnostic-source.json").exists():
        return
    mapping = decode(paths.read(output, "diagnostic-source.json", 16384))
    prefix = (mapping["capturedSource"] + "/").encode()
    replacement = (mapping["requestedSource"] + "/").encode()
    retained = 0
    for path in sorted((output / "logs").glob("*-zig.stderr.txt")):
        for line in paths.read(path.parent, path.name, 4 * 1024 * 1024).splitlines():
            if len(line) > 16384 or prefix not in line:
                continue
            raw = line.replace(prefix, replacement) + b"\n"
            retained += len(raw)
            if retained > 128 * 1024:
                return
            sys.stderr.buffer.write(raw)


def compile_rust(payload: Path, project: Path, output: Path, check, *, executable_approval: str | None = None) -> None:
    from tools.rust_capsule_build import build
    require(sys.platform == "linux" and platform.machine() == "x86_64", "rust-adapter-requires-linux-x86-64")
    cache = project.parent / "build-cache"
    require(cache.is_dir() and output.parent == project.parent, "rust-adapter-owned-attempt-paths")
    sdk = payload / "sdk"
    os.environ.update(PATH=str(sdk / "bin") + os.pathsep + os.defpath, CARGO_HOME=str(cache / "cargo"))
    stage_registry(sdk / "registry", cache / "cargo/registry", check)
    zig = unpack_zig(sdk / "zig.tar.xz", cache / "zig", check)
    version = run_bounded([str(zig), "version"], cwd=project, env=dict(os.environ),
                          timeout_seconds=10, max_output_bytes=1024).stdout.decode().strip()
    require(version == ZIG_VERSION, "guest-linker-version")
    check()
    # Captured compiler isolation must select this validated private Zig copy.
    os.environ["PATH"] = str(zig.parent) + os.pathsep + os.environ["PATH"]
    selected = {}
    if os.path.lexists(sdk / 'rust-socket-runtimes'):
        from tools.dev_rust_socket_runtime import compiler_options
        selected = compiler_options(payload, project, cache, check)
    if not selected and os.path.lexists(sdk / 'rust-thread-runtime'):
        from tools.dev_rust_thread_runtime import compiler_options
        selected = compiler_options(payload, project)
    if not selected and os.path.lexists(sdk / 'rust-http-runtime'):
        from tools.dev_rust_http_runtime import compiler_options
        selected = compiler_options(payload, project, check)
    build(project, output, sdk / "bin/capsule-contracts", None,
          "https://github.com/KirilsTurkins/latent-service-fabric", offline=True,
          host_linker=linker(zig, cache), rust_bin=sdk / "rust/bin", executable_approval=executable_approval,
          **selected)
    check()


def compile_c(payload: Path, project: Path, output: Path, check) -> None:
    from tools.c_capsule_build import build
    require(sys.platform == "linux" and platform.machine() == "x86_64", "c-adapter-requires-linux-x86-64")
    cache = project.parent / "build-cache"
    require(cache.is_dir() and output.parent == project.parent, "c-adapter-owned-attempt-paths")
    sdk = payload / "sdk"
    os.environ["PATH"] = str(sdk / "bin") + os.pathsep + os.defpath
    zig = unpack_zig(sdk / "zig.tar.xz", cache / "zig", check)
    build(project, output, sdk / "bin/capsule-contracts", None,
          "https://github.com/KirilsTurkins/latent-service-fabric",
          installed={"zig": zig, "wit-bindgen": sdk / "bin/wit-bindgen", "wasm-tools": sdk / "bin/wasm-tools"})
    check()


def compile_managed(payload: Path, project: Path, output: Path, check, language: str,
                    *, executable_approval: str | None = None) -> None:
    from tools.dev_managed_tools import unpack
    if executable_approval is not None:
        require(language in {"java", "dotnet"}, "selected-frontend-adapter-has-no-executable-approval-consumer")
        sha(executable_approval)
    require(sys.platform == "linux" and platform.machine() == "x86_64", "managed-adapter-requires-linux-x86-64")
    cache = project.parent / "build-cache"
    require(cache.is_dir() and output.parent == project.parent, "managed-adapter-owned-attempt-paths")
    sdk = payload / "sdk"
    staged = unpack(sdk, cache / "managed", check)
    os.environ["PATH"] = str(sdk / "bin") + os.pathsep + os.defpath
    repository = "https://github.com/KirilsTurkins/latent-service-fabric"
    managed_options = {}
    if language in {"java", "dotnet"}:
        from tools.guest_tls_library import BUNDLE_PATH
        if executable_approval is not None:
            managed_options["executable_approval"] = executable_approval
        tls_archive = sdk / BUNDLE_PATH
        if tls_archive.is_file():
            from tools.guest_dependency_inputs import application_root
            from tools.rust_capsule_project import read_file
            application = application_root(project, language)
            if "guestTls" in json.loads(read_file(application / "capsule-project.json")):
                managed_options["guest_tls_source"] = tls_archive
    if language == "java":
        from tools.java_capsule_build import build
        os.environ.update(JAVA_HOME=str(staged / "jdk"), PATH=str(staged / "jdk/bin") + os.pathsep + os.environ["PATH"])
        build(project, output, sdk / "bin/capsule-contracts", None, repository, staged / "wasi-sdk",
              gradle=str(staged / "gradle/bin/gradle"), offline_cache=staged / "gradle-cache",
              **managed_options)
    elif language == "dotnet":
        from tools.dotnet_guest.build import build
        os.environ["PATH"] = str(staged / "dotnet") + os.pathsep + os.environ["PATH"]
        # The upstream installation receipt names its original absolute path.
        # Only this private copy is relocated; the captured bundle is immutable.
        (staged / "tools/wasi-sdk.json").write_bytes(encode({"path": str(staged / "wasi-sdk")}))
        build(project, output, sdk / "bin/capsule-contracts", None, repository,
              tools=staged / "tools", offline=True, **managed_options)
    elif language == "go":
        from tools import application_dependencies, guest_dependency_inputs
        from tools.go_capsule_build import build
        os.environ["PATH"] = str(staged / "go/bin") + os.pathsep + str(staged / "generator/bin") + os.pathsep + os.environ["PATH"]
        owner, _application, _descriptor = guest_dependency_inputs.layout(project, "go")
        captured = any(os.path.lexists(owner / name)
                       for name in (application_dependencies.MANIFEST, application_dependencies.LOCK))
        # The observed application closure owns its exact module downloads.
        # The build still validates it; partial/unreviewed declarations cannot
        # fall back to the SDK's separate base-project module cache.
        build(project, output, sdk / "bin/capsule-contracts", None, repository,
              offline_cache=None if captured else staged / "go-cache")
    else:
        from tools.typescript_guest.build import build
        from tools.typescript_guest.runtime_bundle import compiler_options
        os.environ["PATH"] = str(staged / "node/bin") + os.pathsep + os.environ["PATH"]
        from tools.guest_dependency_inputs import application_root
        from tools.rust_capsule_project import read_json
        application = application_root(project, 'typescript')
        options = compiler_options(staged, application)
        if 'guestTls' in read_json(application / 'capsule-project.json'):
            archive = sdk / 'typescript-guest-tls'
            require(archive.is_dir(), 'installed-typescript-tls-compiler-required')
            options['guest_tls_tools'] = unpack(archive, cache / 'typescript-guest-tls', check) / 'typescript-tls'
        build(project, output, sdk / "bin/capsule-contracts", None, repository, tools=staged / "tools", **options)
    check()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--language", choices=("rust", "c", "go", "typescript", "java", "dotnet"), required=True)
    parser.add_argument("--executable-approval", help="Exact retained isolated executable-input request identity")
    args = parser.parse_args()
    project, output = Path(os.path.abspath(args.project)), Path(os.path.abspath(args.output))
    # Distribution layout: <payload>/recipe/tools/dev_guest_recipe.py.
    payload = Path(__file__).resolve().parents[2]
    result = {"schemaVersion": "latent.dev.compiler-result.v1", "language": args.language,
              "ownerIssue": {"rust": 544, "c": 545, "typescript": 546, "go": 547, "java": 548, "dotnet": 549}[args.language],
              "cleanup": "reaped", "code": "success"}
    try:
        with owned_cancellation() as cancellation:
            if args.executable_approval is not None:
                require(args.language in {"rust", "java", "dotnet"}, "selected-frontend-adapter-has-no-executable-approval-consumer")
                sha(args.executable_approval)
                if args.language == "rust":
                    compile_rust(payload, project, output, cancellation.check, executable_approval=args.executable_approval)
                else:
                    compile_managed(payload, project, output, cancellation.check, args.language,
                                    executable_approval=args.executable_approval)
            elif args.language in {"java", "dotnet", "go", "typescript"}:
                compile_managed(payload, project, output, cancellation.check, args.language)
            else:
                {"rust": compile_rust, "c": compile_c}[args.language](payload, project, output, cancellation.check)
    except BuildProcessError as error:
        result["code"] = "compiler-process-failed"
        if error.reason in {"process-cleanup", "process-ownership"}:
            result.update(code="compiler-cleanup-unconfirmed", cleanup="uncertain")
    except (KeyboardInterrupt, SystemExit):
        result["code"] = "compiler-cancelled"
    except (ValueError, OSError, RuntimeError) as error:
        result["code"] = "compiler-input-or-build-failed"
        from tools.guest_compatibility_build import FinalComponentIncompatible
        message = str(error)
        if isinstance(error, FinalComponentIncompatible):
            message = error.detail
            if os.environ.get("LSF_DEV_LINK_DIAGNOSTIC") == "1" and error.diagnostic is not None:
                result["linkDiagnostic"] = error.diagnostic
        detail = "".join(character if 32 <= ord(character) != 127 else " " for character in message)[:512]
        sys.stderr.write("Maintained " + args.language + " recipe: " + detail + "\n")
    finally:
        diagnostics(output, args.language)
    sys.stdout.buffer.write(encode(result))
    return 0 if result["code"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
